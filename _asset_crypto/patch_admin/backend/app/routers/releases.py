"""Release lifecycle (create/clone/publish/rollback/diff/delete) & asset upload/import/inspect."""

from __future__ import annotations

import json
import os
import tempfile
import zipfile
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..models import AdminUser, Channel, Release, ReleaseAsset, utcnow
from ..pmac_service import CHUNK_SIZE, StoredAssetMeta, pmac_service
from ..schemas import (
    AssetListResponse,
    AssetOut,
    ChannelOut,
    DiffItem,
    ImportDirRequest,
    ImportDirResponse,
    InspectResult,
    PublishRequest,
    ReleaseCreateRequest,
    ReleaseDiffResponse,
    ReleaseOut,
    RollbackRequest,
    UploadBatchResponse,
)
from ..security import (
    client_ip,
    require_operator,
    require_viewer,
    sanitize_rel_path,
    validate_channel,
    validate_version,
    write_audit,
)

router = APIRouter(prefix="/api", tags=["releases"])

_SKIP_IMPORT_EXTS = {
    ".so", ".dex", ".apk", ".jar", ".zip", ".tsv", ".tmp", ".pmac_tmp", ".jks", ".keystore",
}
_MAX_ZIP_FILES = 15000


def _asset_to_out(a: ReleaseAsset) -> AssetOut:
    return AssetOut(
        id=a.id,
        rel_path=a.rel_path,
        key_id=a.key_id,
        flags=a.flags,
        mode_name="head-16k" if (a.flags & 1) else "full",
        plain_size=a.plain_size,
        plain_md5=a.plain_md5,
        enc_size=a.enc_size,
        enc_md5=a.enc_md5,
        nonce_hex=a.nonce_hex,
        blob_sha256=a.blob_sha256,
        updated_at=a.updated_at,
    )


def _refresh_release_totals(db: Session, rel: Release) -> None:
    cnt, pt_sum, enc_sum = db.execute(
        select(
            func.count(ReleaseAsset.id),
            func.coalesce(func.sum(ReleaseAsset.plain_size), 0),
            func.coalesce(func.sum(ReleaseAsset.enc_size), 0),
        ).where(ReleaseAsset.release_id == rel.id)
    ).one()
    rel.file_count = int(cnt or 0)
    rel.total_plain_bytes = int(pt_sum or 0)
    rel.total_enc_bytes = int(enc_sum or 0)


def _upsert_asset(db: Session, rel_id: int, rel_path: str, meta: StoredAssetMeta) -> ReleaseAsset:
    existing = db.scalar(
        select(ReleaseAsset).where(
            ReleaseAsset.release_id == rel_id,
            ReleaseAsset.rel_path == rel_path,
        )
    )
    if existing is not None:
        existing.key_id = meta.key_id
        existing.flags = meta.flags
        existing.plain_size = meta.plain_size
        existing.plain_md5 = meta.plain_md5
        existing.enc_size = meta.enc_size
        existing.enc_md5 = meta.enc_md5
        existing.nonce_hex = meta.nonce_hex
        existing.blob_sha256 = meta.blob_sha256
        existing.updated_at = utcnow()
        return existing

    row = ReleaseAsset(
        release_id=rel_id,
        rel_path=rel_path,
        key_id=meta.key_id,
        flags=meta.flags,
        plain_size=meta.plain_size,
        plain_md5=meta.plain_md5,
        enc_size=meta.enc_size,
        enc_md5=meta.enc_md5,
        nonce_hex=meta.nonce_hex,
        blob_sha256=meta.blob_sha256,
    )
    db.add(row)
    return row


def _release_to_out(
    db: Session,
    rel: Release,
    channel_map: Optional[Dict[int, List[str]]] = None,
) -> ReleaseOut:
    if channel_map is None:
        chs = db.scalars(select(Channel).where(Channel.active_release_id == rel.id)).all()
        active_channels = sorted(c.name for c in chs)
    else:
        active_channels = sorted(channel_map.get(rel.id, []))
    kids = sorted(
        int(k)
        for k in db.scalars(
            select(ReleaseAsset.key_id).where(ReleaseAsset.release_id == rel.id).distinct()
        ).all()
    )
    return ReleaseOut(
        id=rel.id,
        version=rel.version,
        status=rel.status,
        min_client_version=rel.min_client_version,
        notes=rel.notes,
        parent_version=rel.parent_version,
        file_count=rel.file_count,
        total_plain_bytes=rel.total_plain_bytes,
        total_enc_bytes=rel.total_enc_bytes,
        created_by=rel.created_by,
        created_at=rel.created_at,
        published_at=rel.published_at,
        active_channels=active_channels,
        key_ids=kids,
    )


def channel_to_out(ch: Channel) -> ChannelOut:
    act = ch.active_release
    prev = ch.previous_release
    return ChannelOut(
        name=ch.name,
        description=ch.description,
        active_version=act.version if act else None,
        previous_version=prev.version if prev else None,
        active_file_count=act.file_count if act else 0,
        active_enc_bytes=act.total_enc_bytes if act else 0,
        updated_by=ch.updated_by,
        updated_at=ch.updated_at,
    )


def compute_release_diff(
    db: Session,
    from_rel: Release,
    to_rel: Release,
    *,
    limit: int = 5000,
) -> ReleaseDiffResponse:
    old_map = {
        r.rel_path: (r.enc_size, r.enc_md5)
        for r in db.execute(
            select(ReleaseAsset.rel_path, ReleaseAsset.enc_size, ReleaseAsset.enc_md5).where(
                ReleaseAsset.release_id == from_rel.id
            )
        ).all()
    }
    new_map = {
        r.rel_path: (r.enc_size, r.enc_md5, r.key_id)
        for r in db.execute(
            select(
                ReleaseAsset.rel_path,
                ReleaseAsset.enc_size,
                ReleaseAsset.enc_md5,
                ReleaseAsset.key_id,
            ).where(ReleaseAsset.release_id == to_rel.id)
        ).all()
    }

    items: List[DiffItem] = []
    added = modified = removed = dl_bytes = 0

    for path in sorted(new_map.keys()):
        nsz, nmd5, nkid = new_map[path]
        old = old_map.get(path)
        if old is None:
            added += 1
            dl_bytes += nsz
            if len(items) < limit:
                items.append(
                    DiffItem(
                        rel_path=path,
                        change="added",
                        new_enc_size=nsz,
                        new_enc_md5=nmd5,
                        new_key_id=nkid,
                    )
                )
        elif old[1] != nmd5 or old[0] != nsz:
            modified += 1
            dl_bytes += nsz
            if len(items) < limit:
                items.append(
                    DiffItem(
                        rel_path=path,
                        change="modified",
                        old_enc_size=old[0],
                        new_enc_size=nsz,
                        old_enc_md5=old[1],
                        new_enc_md5=nmd5,
                        new_key_id=nkid,
                    )
                )

    for path in sorted(old_map.keys()):
        if path not in new_map:
            osz, omd5 = old_map[path]
            removed += 1
            if len(items) < limit:
                items.append(
                    DiffItem(
                        rel_path=path,
                        change="removed",
                        old_enc_size=osz,
                        old_enc_md5=omd5,
                    )
                )

    return ReleaseDiffResponse(
        from_version=from_rel.version,
        to_version=to_rel.version,
        added_count=added,
        modified_count=modified,
        removed_count=removed,
        download_bytes=dl_bytes,
        items=items,
    )


async def _save_upload_to_temp(upload: UploadFile, max_bytes: int) -> Path:
    fd, tmp_name = tempfile.mkstemp(prefix="pmac_up_", dir=str(pmac_service.tmp_dir))
    tmp_path = Path(tmp_name)
    written = 0
    try:
        with os.fdopen(fd, "wb") as fout:
            while True:
                chunk = await upload.read(CHUNK_SIZE)
                if not chunk:
                    break
                written += len(chunk)
                if written > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"Upload exceeds MAX_UPLOAD_MIB limit ({max_bytes // (1024*1024)} MiB)",
                    )
                fout.write(chunk)
        return tmp_path
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _get_draft_or_409(db: Session, version: str) -> Release:
    ver = validate_version(version)
    rel = db.scalar(select(Release).where(Release.version == ver))
    if rel is None:
        raise HTTPException(status_code=404, detail=f"Release '{ver}' not found")
    if rel.status != "draft":
        raise HTTPException(
            status_code=409,
            detail=f"Release '{ver}' is '{rel.status}' and immutable. Clone it into a new draft version.",
        )
    return rel


# ---- Release CRUD ----

@router.get("/releases", response_model=List[ReleaseOut])
def list_releases(
    _user: AdminUser = Depends(require_viewer),
    db: Session = Depends(get_db),
) -> List[ReleaseOut]:
    rows = db.scalars(select(Release).order_by(Release.created_at.desc(), Release.id.desc())).all()
    ch_map: Dict[int, List[str]] = {}
    for ch in db.scalars(select(Channel)).all():
        if ch.active_release_id is not None:
            ch_map.setdefault(ch.active_release_id, []).append(ch.name)
    return [_release_to_out(db, r, ch_map) for r in rows]


@router.post("/releases", response_model=ReleaseOut, status_code=201)
def create_release(
    body: ReleaseCreateRequest,
    request: Request,
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> ReleaseOut:
    ver = validate_version(body.version)
    if db.scalar(select(Release).where(Release.version == ver)) is not None:
        raise HTTPException(status_code=409, detail=f"Release '{ver}' already exists")

    parent: Optional[Release] = None
    if body.clone_from:
        pver = validate_version(body.clone_from)
        parent = db.scalar(select(Release).where(Release.version == pver))
        if parent is None:
            raise HTTPException(status_code=404, detail=f"Source release '{pver}' not found")

    rel = Release(
        version=ver,
        status="draft",
        min_client_version=body.min_client_version.strip(),
        notes=body.notes.strip(),
        parent_version=parent.version if parent else None,
        created_by=user.username,
    )
    db.add(rel)
    db.flush()

    # Instant zero-copy metadata clone pointing to the exact same deduplicated blobs!
    if parent is not None:
        src_rows = db.scalars(select(ReleaseAsset).where(ReleaseAsset.release_id == parent.id)).all()
        if src_rows:
            db.bulk_insert_mappings(
                ReleaseAsset,
                [
                    {
                        "release_id": rel.id,
                        "rel_path": a.rel_path,
                        "key_id": a.key_id,
                        "flags": a.flags,
                        "plain_size": a.plain_size,
                        "plain_md5": a.plain_md5,
                        "enc_size": a.enc_size,
                        "enc_md5": a.enc_md5,
                        "nonce_hex": a.nonce_hex,
                        "blob_sha256": a.blob_sha256,
                        "updated_at": a.updated_at,
                    }
                    for a in src_rows
                ],
            )
            rel.file_count = parent.file_count
            rel.total_plain_bytes = parent.total_plain_bytes
            rel.total_enc_bytes = parent.total_enc_bytes

    write_audit(
        db,
        actor=user.username,
        action="release.create",
        target=ver,
        detail=f"clone_from={parent.version if parent else 'none'} files={rel.file_count}",
        ip_address=client_ip(request),
    )
    db.commit()
    db.refresh(rel)
    return _release_to_out(db, rel)


@router.get("/releases/{version}", response_model=ReleaseOut)
def get_release(
    version: str,
    _user: AdminUser = Depends(require_viewer),
    db: Session = Depends(get_db),
) -> ReleaseOut:
    ver = validate_version(version)
    rel = db.scalar(select(Release).where(Release.version == ver))
    if rel is None:
        raise HTTPException(status_code=404, detail=f"Release '{ver}' not found")
    return _release_to_out(db, rel)


@router.delete("/releases/{version}", status_code=204)
def delete_draft_release(
    version: str,
    request: Request,
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> None:
    rel = _get_draft_or_409(db, version)
    write_audit(
        db,
        actor=user.username,
        action="release.delete_draft",
        target=rel.version,
        detail=f"files={rel.file_count}",
        ip_address=client_ip(request),
    )
    db.delete(rel)
    db.commit()


# ---- Publish & Rollback ----

@router.post("/releases/{version}/publish", response_model=ChannelOut)
def publish_release(
    version: str,
    body: PublishRequest,
    request: Request,
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> ChannelOut:
    ver = validate_version(version)
    ch_name = validate_channel(body.channel)
    rel = db.scalar(select(Release).where(Release.version == ver))
    if rel is None:
        raise HTTPException(status_code=404, detail=f"Release '{ver}' not found")
    if rel.file_count == 0:
        raise HTTPException(status_code=400, detail="Cannot publish an empty release (0 assets)")

    if rel.status == "draft":
        rel.status = "published"
        rel.published_at = utcnow()
    if body.notes is not None and body.notes.strip():
        rel.notes = body.notes.strip()

    ch = db.get(Channel, ch_name)
    if ch is None:
        ch = Channel(name=ch_name, description=f"Channel {ch_name}")
        db.add(ch)
        db.flush()

    prev_ver = ch.active_release.version if ch.active_release else None
    if ch.active_release_id != rel.id:
        ch.previous_release_id = ch.active_release_id
        ch.active_release_id = rel.id
    ch.updated_by = user.username
    ch.updated_at = utcnow()

    write_audit(
        db,
        actor=user.username,
        action="release.publish",
        target=f"{ch_name}:{ver}",
        detail=f"previous={prev_ver or 'none'} files={rel.file_count} enc_bytes={rel.total_enc_bytes}",
        ip_address=client_ip(request),
    )
    db.commit()
    db.refresh(ch)
    return channel_to_out(ch)


@router.post("/channels/{channel}/rollback", response_model=ChannelOut)
def rollback_channel(
    channel: str,
    body: RollbackRequest,
    request: Request,
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> ChannelOut:
    ch_name = validate_channel(channel)
    ch = db.get(Channel, ch_name)
    if ch is None:
        raise HTTPException(status_code=404, detail=f"Channel '{ch_name}' not found")

    if body.target_version:
        tver = validate_version(body.target_version)
        target = db.scalar(select(Release).where(Release.version == tver))
        if target is None:
            raise HTTPException(status_code=404, detail=f"Release '{tver}' not found")
        if target.status == "draft":
            raise HTTPException(
                status_code=400,
                detail=f"Cannot roll back to draft release '{tver}'. Publish it instead.",
            )
    else:
        if ch.previous_release_id is None:
            raise HTTPException(
                status_code=400,
                detail=f"Channel '{ch_name}' has no previous release to roll back to",
            )
        target = db.get(Release, ch.previous_release_id)
        if target is None:
            raise HTTPException(status_code=404, detail="Previous release record missing")

    old_ver = ch.active_release.version if ch.active_release else None
    if ch.active_release_id == target.id:
        raise HTTPException(status_code=400, detail=f"Channel '{ch_name}' is already on '{target.version}'")

    ch.previous_release_id = ch.active_release_id
    ch.active_release_id = target.id
    ch.updated_by = user.username
    ch.updated_at = utcnow()

    write_audit(
        db,
        actor=user.username,
        action="channel.rollback",
        target=f"{ch_name}:{target.version}",
        detail=f"from={old_ver or 'none'} -> to={target.version}",
        ip_address=client_ip(request),
    )
    db.commit()
    db.refresh(ch)
    return channel_to_out(ch)


# ---- Diff ----

@router.get("/releases/{to_version}/diff/{from_version}", response_model=ReleaseDiffResponse)
def diff_releases(
    to_version: str,
    from_version: str,
    limit: int = Query(default=2000, ge=1, le=20000),
    _user: AdminUser = Depends(require_viewer),
    db: Session = Depends(get_db),
) -> ReleaseDiffResponse:
    f_ver = validate_version(from_version)
    t_ver = validate_version(to_version)
    from_rel = db.scalar(select(Release).where(Release.version == f_ver))
    to_rel = db.scalar(select(Release).where(Release.version == t_ver))
    if from_rel is None:
        raise HTTPException(status_code=404, detail=f"Release '{f_ver}' not found")
    if to_rel is None:
        raise HTTPException(status_code=404, detail=f"Release '{t_ver}' not found")
    return compute_release_diff(db, from_rel, to_rel, limit=limit)


# ---- Assets ----

@router.get("/releases/{version}/assets", response_model=AssetListResponse)
def list_release_assets(
    version: str,
    q: str = Query(default="", max_length=200),
    ext: str = Query(default="", max_length=16),
    key_id: Optional[int] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    _user: AdminUser = Depends(require_viewer),
    db: Session = Depends(get_db),
) -> AssetListResponse:
    ver = validate_version(version)
    rel = db.scalar(select(Release).where(Release.version == ver))
    if rel is None:
        raise HTTPException(status_code=404, detail=f"Release '{ver}' not found")

    stmt = select(ReleaseAsset).where(ReleaseAsset.release_id == rel.id)
    if q.strip():
        stmt = stmt.where(ReleaseAsset.rel_path.ilike(f"%{q.strip()}%"))
    if ext.strip():
        e = ext.strip().lower()
        if not e.startswith("."):
            e = "." + e
        stmt = stmt.where(ReleaseAsset.rel_path.ilike(f"%{e}"))
    if key_id is not None:
        stmt = stmt.where(ReleaseAsset.key_id == key_id)

    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(
        stmt.order_by(ReleaseAsset.rel_path).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return AssetListResponse(
        version=ver,
        total=total,
        page=page,
        page_size=page_size,
        items=[_asset_to_out(a) for a in rows],
    )


@router.post("/releases/{version}/assets/upload", response_model=UploadBatchResponse)
async def upload_assets(
    version: str,
    request: Request,
    files: List[UploadFile] = File(...),
    prefix: str = Form(default=""),
    rel_paths_json: str = Form(default=""),
    mode: str = Form(default="full"),
    nonce_mode: str = Form(default="deterministic"),
    key_id: Optional[int] = Form(default=None),
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> UploadBatchResponse:
    if mode not in ("full", "head"):
        raise HTTPException(status_code=400, detail="mode must be 'full' or 'head'")
    if nonce_mode not in ("deterministic", "random"):
        raise HTTPException(status_code=400, detail="nonce_mode must be 'deterministic' or 'random'")

    rel = _get_draft_or_409(db, version)
    explicit_paths: List[str] = []
    if rel_paths_json.strip():
        try:
            parsed = json.loads(rel_paths_json)
            if not isinstance(parsed, list) or len(parsed) != len(files):
                raise ValueError("rel_paths_json length must match files count")
            explicit_paths = [str(x) for x in parsed]
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid rel_paths_json: {exc}")

    clean_prefix = ""
    if prefix.strip():
        try:
            clean_prefix = sanitize_rel_path(prefix) + "/"
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid prefix: {exc}")

    uploaded_rows: List[ReleaseAsset] = []
    already_pmac = 0
    errors: List[str] = []

    for idx, up in enumerate(files):
        raw_name = explicit_paths[idx] if explicit_paths else (up.filename or "")
        try:
            rel_path = sanitize_rel_path(clean_prefix + raw_name)
        except ValueError as exc:
            errors.append(f"{raw_name!r}: {exc}")
            continue

        tmp_path = await _save_upload_to_temp(up, settings.max_upload_bytes)
        try:
            meta = pmac_service.ingest_file(
                tmp_path,
                rel_path,
                mode=mode,
                nonce_mode=nonce_mode,
                key_id=key_id,
            )
            if meta.was_already_pmac:
                already_pmac += 1
            row = _upsert_asset(db, rel.id, rel_path, meta)
            uploaded_rows.append(row)
        except ValueError as exc:
            errors.append(f"{rel_path}: {exc}")
        finally:
            tmp_path.unlink(missing_ok=True)
            await up.close()

    db.flush()
    _refresh_release_totals(db, rel)
    write_audit(
        db,
        actor=user.username,
        action="asset.upload",
        target=rel.version,
        detail=f"count={len(uploaded_rows)} reused_pmac={already_pmac} errors={len(errors)} mode={mode}",
        ip_address=client_ip(request),
    )
    db.commit()
    for r in uploaded_rows:
        db.refresh(r)

    return UploadBatchResponse(
        version=rel.version,
        uploaded=len(uploaded_rows),
        skipped_already_encrypted_imported=already_pmac,
        errors=errors,
        items=[_asset_to_out(r) for r in uploaded_rows],
    )


@router.post("/releases/{version}/assets/upload-zip", response_model=UploadBatchResponse)
async def upload_assets_zip(
    version: str,
    request: Request,
    archive: UploadFile = File(...),
    prefix: str = Form(default=""),
    mode: str = Form(default="full"),
    nonce_mode: str = Form(default="deterministic"),
    key_id: Optional[int] = Form(default=None),
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> UploadBatchResponse:
    if mode not in ("full", "head"):
        raise HTTPException(status_code=400, detail="mode must be 'full' or 'head'")
    if nonce_mode not in ("deterministic", "random"):
        raise HTTPException(status_code=400, detail="nonce_mode must be 'deterministic' or 'random'")

    rel = _get_draft_or_409(db, version)
    clean_prefix = ""
    if prefix.strip():
        try:
            clean_prefix = sanitize_rel_path(prefix) + "/"
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid prefix: {exc}")

    zip_tmp = await _save_upload_to_temp(archive, settings.max_upload_bytes)
    await archive.close()

    uploaded_rows: List[ReleaseAsset] = []
    already_pmac = 0
    errors: List[str] = []
    extracted_total = 0
    max_extracted = settings.max_upload_bytes * 2

    try:
        with zipfile.ZipFile(zip_tmp, "r") as zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
            if len(infos) > _MAX_ZIP_FILES:
                raise HTTPException(status_code=400, detail=f"ZIP contains too many files (> {_MAX_ZIP_FILES})")
            for info in infos:
                name = info.filename.replace("\\", "/")
                if name.startswith("__MACOSX/") or name.endswith("/.DS_Store") or name == ".DS_Store":
                    continue
                try:
                    rel_path = sanitize_rel_path(clean_prefix + name)
                except ValueError as exc:
                    errors.append(f"{name!r}: {exc}")
                    continue

                fd, member_tmp_name = tempfile.mkstemp(prefix="pmac_z_", dir=str(pmac_service.tmp_dir))
                member_tmp = Path(member_tmp_name)
                try:
                    with zf.open(info, "r") as zin, os.fdopen(fd, "wb") as mout:
                        while True:
                            buf = zin.read(CHUNK_SIZE)
                            if not buf:
                                break
                            extracted_total += len(buf)
                            if extracted_total > max_extracted:
                                raise HTTPException(status_code=413, detail="ZIP expanded size limit exceeded")
                            mout.write(buf)
                    meta = pmac_service.ingest_file(
                        member_tmp, rel_path, mode=mode, nonce_mode=nonce_mode, key_id=key_id
                    )
                    if meta.was_already_pmac:
                        already_pmac += 1
                    uploaded_rows.append(_upsert_asset(db, rel.id, rel_path, meta))
                except ValueError as exc:
                    errors.append(f"{rel_path}: {exc}")
                finally:
                    member_tmp.unlink(missing_ok=True)
    except zipfile.BadZipFile:
        raise HTTPException(status_code=400, detail="Uploaded file is not a valid ZIP archive")
    finally:
        zip_tmp.unlink(missing_ok=True)

    db.flush()
    _refresh_release_totals(db, rel)
    write_audit(
        db,
        actor=user.username,
        action="asset.upload_zip",
        target=rel.version,
        detail=f"file={archive.filename!r} count={len(uploaded_rows)} reused_pmac={already_pmac} errors={len(errors)}",
        ip_address=client_ip(request),
    )
    db.commit()
    return UploadBatchResponse(
        version=rel.version,
        uploaded=len(uploaded_rows),
        skipped_already_encrypted_imported=already_pmac,
        errors=errors,
        items=[_asset_to_out(r) for r in uploaded_rows[:100]],
    )


@router.post("/releases/{version}/assets/import-dir", response_model=ImportDirResponse)
def import_local_dir(
    version: str,
    body: ImportDirRequest,
    request: Request,
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> ImportDirResponse:
    """Import an existing directory on the server (auto-encrypts plain files, verifies PMAC files)."""
    rel = _get_draft_or_409(db, version)
    src = Path(body.source_dir).resolve()
    if not src.is_dir():
        raise HTTPException(status_code=404, detail=f"Directory not found: {src}")

    if settings.import_allowed_roots:
        allowed = any(
            src == root or str(src).lower().startswith(str(root).lower() + os.sep)
            for root in settings.import_allowed_roots
        )
        if not allowed:
            raise HTTPException(
                status_code=403,
                detail="Directory is outside IMPORT_ALLOWED_ROOTS configured on the server",
            )
    elif settings.is_production:
        raise HTTPException(
            status_code=403,
            detail="Set IMPORT_ALLOWED_ROOTS to enable server-side directory import in production",
        )

    clean_prefix = ""
    if body.prefix.strip():
        try:
            clean_prefix = sanitize_rel_path(body.prefix) + "/"
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid prefix: {exc}")

    imported = enc_new = reused = total_bytes = 0
    errors: List[str] = []

    for root_str, dirs, files in os.walk(src):
        dirs[:] = sorted(
            d for d in dirs if d not in {".git", "__pycache__", "_asset_crypto"} and (body.include_obb or d != "_obb")
        )
        for fn in sorted(files):
            ext = Path(fn).suffix.lower()
            if ext in _SKIP_IMPORT_EXTS or (ext == ".obb" and not body.include_obb):
                continue
            if fn == "obb_info.txt":
                continue
            full = Path(root_str) / fn
            try:
                rel_path = sanitize_rel_path(clean_prefix + full.relative_to(src).as_posix())
                meta = pmac_service.ingest_file(
                    full,
                    rel_path,
                    mode=body.mode,
                    nonce_mode=body.nonce_mode,
                    key_id=body.key_id,
                )
                _upsert_asset(db, rel.id, rel_path, meta)
                imported += 1
                total_bytes += meta.enc_size
                if meta.was_already_pmac:
                    reused += 1
                else:
                    enc_new += 1
                if imported % 500 == 0:
                    db.flush()
            except Exception as exc:
                errors.append(f"{fn}: {exc}")

    db.flush()
    _refresh_release_totals(db, rel)
    write_audit(
        db,
        actor=user.username,
        action="asset.import_dir",
        target=rel.version,
        detail=f"src={src} imported={imported} enc_new={enc_new} reused_pmac={reused} errors={len(errors)}",
        ip_address=client_ip(request),
    )
    db.commit()
    return ImportDirResponse(
        version=rel.version,
        source_dir=str(src),
        imported=imported,
        encrypted_new=enc_new,
        reused_pmac=reused,
        total_enc_bytes=total_bytes,
        errors=errors[:50],
    )


@router.delete("/releases/{version}/assets/{rel_path:path}", status_code=204)
def delete_release_asset(
    version: str,
    rel_path: str,
    request: Request,
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> None:
    rel = _get_draft_or_409(db, version)
    try:
        clean = sanitize_rel_path(rel_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    row = db.scalar(
        select(ReleaseAsset).where(ReleaseAsset.release_id == rel.id, ReleaseAsset.rel_path == clean)
    )
    if row is None:
        raise HTTPException(status_code=404, detail=f"Asset '{clean}' not found in '{rel.version}'")
    db.delete(row)
    db.flush()
    _refresh_release_totals(db, rel)
    write_audit(
        db,
        actor=user.username,
        action="asset.delete",
        target=f"{rel.version}:{clean}",
        ip_address=client_ip(request),
    )
    db.commit()


@router.post("/assets/inspect", response_model=InspectResult)
async def inspect_uploaded_asset(
    file: UploadFile = File(...),
    _user: AdminUser = Depends(require_viewer),
) -> InspectResult:
    """Verify whether an uploaded file has a valid PMAC v1 header + Poly1305 tag."""
    tmp_path = await _save_upload_to_temp(file, settings.max_upload_bytes)
    fname = file.filename or "upload.bin"
    await file.close()
    try:
        info = pmac_service.inspect_file(tmp_path, fname)
        return InspectResult(**info)
    finally:
        tmp_path.unlink(missing_ok=True)
