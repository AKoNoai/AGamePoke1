"""Public Patch / CDN distribution endpoints (supports HTTP Range, ETag, immutable caching)."""

from __future__ import annotations

import re
from typing import Iterator, Literal, Optional, Tuple

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..models import Channel, Release, ReleaseAsset
from ..pmac_service import pmac_service
from ..security import decode_access_token, sanitize_rel_path, validate_channel, validate_version
from .releases import compute_release_diff

router = APIRouter(prefix="/cdn", tags=["cdn"])

_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
_STREAM_CHUNK = 256 * 1024  # 256 KiB


def _parse_single_range(range_header: str, file_size: int) -> Optional[Tuple[int, int]]:
    m = _RANGE_RE.match(range_header.strip())
    if not m:
        return None
    s_str, e_str = m.group(1), m.group(2)
    if not s_str and not e_str:
        return None
    if not s_str:
        # Suffix range: bytes=-N
        suffix = int(e_str)
        if suffix <= 0:
            raise HTTPException(status_code=416, detail="Invalid suffix range", headers={"Content-Range": f"bytes */{file_size}"})
        start = max(0, file_size - suffix)
        return start, file_size - 1
    start = int(s_str)
    end = int(e_str) if e_str else file_size - 1
    if start >= file_size or start > end:
        raise HTTPException(status_code=416, detail="Range not satisfiable", headers={"Content-Range": f"bytes */{file_size}"})
    return start, min(end, file_size - 1)


def _iter_file_range(path, start: int, length: int) -> Iterator[bytes]:
    with open(path, "rb") as f:
        f.seek(start)
        rem = length
        while rem > 0:
            chunk = f.read(min(_STREAM_CHUNK, rem))
            if not chunk:
                break
            yield chunk
            rem -= len(chunk)


def _url(path: str) -> str:
    return f"{settings.cdn_base_url}{path}" if settings.cdn_base_url else path


def _can_read_draft(allow_draft: bool, authorization: Optional[str]) -> bool:
    if not allow_draft or not authorization:
        return False
    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return False
    try:
        decode_access_token(parts[1])
        return True
    except Exception:
        return False


@router.get("/channels/{channel}/latest.json")
def channel_latest(channel: str, db: Session = Depends(get_db)) -> dict:
    ch_name = validate_channel(channel)
    ch = db.get(Channel, ch_name)
    if ch is None or ch.active_release is None:
        raise HTTPException(status_code=404, detail=f"No active published release on channel '{ch_name}'")
    rel = ch.active_release
    kids = sorted(
        int(k)
        for k in db.scalars(
            select(ReleaseAsset.key_id).where(ReleaseAsset.release_id == rel.id).distinct()
        ).all()
    )
    return {
        "schema": 1,
        "channel": ch.name,
        "version": rel.version,
        "min_client_version": rel.min_client_version,
        "file_count": rel.file_count,
        "total_plain_bytes": rel.total_plain_bytes,
        "total_enc_bytes": rel.total_enc_bytes,
        "key_ids": kids,
        "published_at": rel.published_at.isoformat() if rel.published_at else None,
        "notes": rel.notes,
        "manifest_json_url": _url(f"/cdn/releases/{rel.version}/manifest.json"),
        "patch_seed_url": _url(f"/cdn/releases/{rel.version}/patch_seed.tsv"),
        "patch_seed_pmac_url": _url(f"/cdn/releases/{rel.version}/patch_seed.tsv?wrap_pmac=1"),
        "files_base_url": _url(f"/cdn/releases/{rel.version}/files"),
    }


@router.get("/releases/{version}/manifest.json")
def release_manifest_json(
    version: str,
    allow_draft: bool = Query(default=False),
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
    db: Session = Depends(get_db),
) -> dict:
    ver = validate_version(version)
    rel = db.scalar(select(Release).where(Release.version == ver))
    if rel is None or (rel.status == "draft" and not _can_read_draft(allow_draft, authorization)):
        raise HTTPException(status_code=404, detail=f"Published release '{ver}' not found")
    rows = db.scalars(
        select(ReleaseAsset).where(ReleaseAsset.release_id == rel.id).order_by(ReleaseAsset.rel_path)
    ).all()
    return {
        "schema": 1,
        "format": "pmac-v1",
        "version": rel.version,
        "status": rel.status,
        "min_client_version": rel.min_client_version,
        "file_count": len(rows),
        "total_plain_bytes": rel.total_plain_bytes,
        "total_enc_bytes": rel.total_enc_bytes,
        "files": [
            {
                "path": a.rel_path,
                "enc_size": a.enc_size,
                "enc_md5": a.enc_md5,
                "plain_size": a.plain_size,
                "plain_md5": a.plain_md5,
                "key_id": a.key_id,
                "mode": "head-16k" if (a.flags & 1) else "full",
            }
            for a in rows
        ],
    }


@router.get("/releases/{version}/patch_seed.tsv")
def release_patch_seed_tsv(
    version: str,
    mode: Literal["encrypted", "plaintext"] = Query(default="encrypted"),
    wrap_pmac: bool = Query(default=False, description="Encrypt the TSV itself as PMAC v1 for APK assets/"),
    include_obb: bool = Query(default=False),
    allow_draft: bool = Query(default=False),
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
    db: Session = Depends(get_db),
) -> Response:
    ver = validate_version(version)
    rel = db.scalar(select(Release).where(Release.version == ver))
    if rel is None or (rel.status == "draft" and not _can_read_draft(allow_draft, authorization)):
        raise HTTPException(status_code=404, detail=f"Published release '{ver}' not found")

    rows = db.scalars(
        select(ReleaseAsset).where(ReleaseAsset.release_id == rel.id).order_by(ReleaseAsset.rel_path)
    ).all()
    lines = []
    for a in rows:
        if not include_obb and (a.rel_path.startswith("_obb/") or a.rel_path.lower().endswith(".obb")):
            continue
        if mode == "plaintext":
            lines.append(f"{a.rel_path}\t{a.plain_size}\t{a.plain_md5}")
        else:
            lines.append(f"{a.rel_path}\t{a.enc_size}\t{a.enc_md5}")
    payload = ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8")

    cache = "public, max-age=300" if rel.status != "draft" else "no-store"
    if wrap_pmac:
        enc_blob = pmac_service.encrypt_bytes_active(payload, rel_path="patch_seed.tsv")
        return Response(
            content=enc_blob,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": f'attachment; filename="patch_seed_{ver}.pmac.tsv"',
                "Cache-Control": cache,
            },
        )
    return Response(
        content=payload,
        media_type="text/tab-separated-values; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="patch_seed_{ver}.{mode}.tsv"',
            "Cache-Control": cache,
        },
    )


@router.get("/releases/{to_version}/diff/{from_version}.json")
def cdn_delta_diff(to_version: str, from_version: str, db: Session = Depends(get_db)):
    f_ver = validate_version(from_version)
    t_ver = validate_version(to_version)
    from_rel = db.scalar(select(Release).where(Release.version == f_ver, Release.status != "draft"))
    to_rel = db.scalar(select(Release).where(Release.version == t_ver, Release.status != "draft"))
    if from_rel is None or to_rel is None:
        raise HTTPException(status_code=404, detail="Published release not found")
    return compute_release_diff(db, from_rel, to_rel, limit=20000)


@router.get("/releases/{version}/files/{rel_path:path}")
def download_asset_blob(
    version: str,
    rel_path: str,
    allow_draft: bool = Query(default=False),
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
    range_header: Optional[str] = Header(default=None, alias="Range"),
    if_none_match: Optional[str] = Header(default=None, alias="If-None-Match"),
    db: Session = Depends(get_db),
) -> Response:
    ver = validate_version(version)
    try:
        clean = sanitize_rel_path(rel_path)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid asset path")

    rel = db.scalar(select(Release).where(Release.version == ver))
    if rel is None or (rel.status == "draft" and not _can_read_draft(allow_draft, authorization)):
        raise HTTPException(status_code=404, detail=f"Release '{ver}' not found")

    asset = db.scalar(
        select(ReleaseAsset).where(ReleaseAsset.release_id == rel.id, ReleaseAsset.rel_path == clean)
    )
    if asset is None:
        raise HTTPException(status_code=404, detail="Asset not found")

    blob_path = pmac_service.blob_path(asset.blob_sha256)
    if not blob_path.is_file():
        raise HTTPException(status_code=500, detail="Asset blob missing from storage")

    etag = f'"{asset.enc_md5}"'
    cache_ctrl = (
        "public, max-age=31536000, immutable"
        if rel.status != "draft"
        else "no-store"
    )
    if if_none_match and if_none_match.strip() == etag:
        return Response(status_code=304, headers={"ETag": etag, "Cache-Control": cache_ctrl})

    file_size = blob_path.stat().st_size
    common_headers = {
        "Accept-Ranges": "bytes",
        "ETag": etag,
        "Cache-Control": cache_ctrl,
        "X-PMAC-Key-Id": str(asset.key_id),
        "X-PMAC-Plain-Size": str(asset.plain_size),
    }

    if range_header and file_size > 0:
        parsed = _parse_single_range(range_header, file_size)
        if parsed is not None:
            start, end = parsed
            length = end - start + 1
            return StreamingResponse(
                _iter_file_range(blob_path, start, length),
                status_code=206,
                media_type="application/octet-stream",
                headers={
                    **common_headers,
                    "Content-Range": f"bytes {start}-{end}/{file_size}",
                    "Content-Length": str(length),
                },
            )

    return StreamingResponse(
        _iter_file_range(blob_path, 0, file_size),
        status_code=200,
        media_type="application/octet-stream",
        headers={
            **common_headers,
            "Content-Length": str(file_size),
        },
    )
