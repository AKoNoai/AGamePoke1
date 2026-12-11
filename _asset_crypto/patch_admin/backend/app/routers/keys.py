"""PMAC v1 encryption key metadata, rotation, C header export, and draft re-encryption.

SECURITY: Plaintext 256-bit key bytes (`key_hex`) are NEVER returned by any endpoint.
"""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import AdminUser, EncryptionKey, Release, ReleaseAsset, utcnow
from ..pmac_service import pmac_service
from ..schemas import (
    KeyOut,
    ReencryptReleaseRequest,
    ReencryptReleaseResult,
    RotateKeyRequest,
)
from ..security import client_ip, require_admin, require_viewer, validate_version, write_audit

router = APIRouter(prefix="/api/keys", tags=["keys"])


def sync_keys_metadata(db: Session) -> List[EncryptionKey]:
    """Mirror keyring JSON metadata (fingerprint only, no secrets) into DB."""
    records = pmac_service.list_key_records()
    seen_ids = set()
    for rec in records:
        seen_ids.add(rec.key_id)
        row = db.get(EncryptionKey, rec.key_id)
        if row is None:
            row = EncryptionKey(
                key_id=rec.key_id,
                fingerprint=rec.fingerprint,
                is_active=rec.is_active,
                note=rec.note,
                created_at=rec.created_at,
            )
            db.add(row)
        else:
            row.fingerprint = rec.fingerprint
            row.is_active = rec.is_active
            if rec.note:
                row.note = rec.note
    for row in db.scalars(select(EncryptionKey)).all():
        if row.key_id not in seen_ids:
            row.is_active = False
    db.flush()
    return list(db.scalars(select(EncryptionKey).order_by(EncryptionKey.key_id)).all())


def _build_key_out(row: EncryptionKey, count: int) -> KeyOut:
    return KeyOut(
        key_id=row.key_id,
        fingerprint_short=row.fingerprint[:16],
        fingerprint=row.fingerprint,
        is_active=row.is_active,
        note=row.note,
        created_at=row.created_at,
        asset_count=count,
    )


@router.get("", response_model=List[KeyOut])
def list_keys(
    _user: AdminUser = Depends(require_viewer),
    db: Session = Depends(get_db),
) -> List[KeyOut]:
    rows = sync_keys_metadata(db)
    db.commit()
    counts = dict(
        db.execute(
            select(ReleaseAsset.key_id, func.count(ReleaseAsset.id)).group_by(ReleaseAsset.key_id)
        ).all()
    )
    return [_build_key_out(r, int(counts.get(r.key_id, 0))) for r in rows]


@router.post("/rotate", response_model=KeyOut, status_code=201)
def rotate_key(
    body: RotateKeyRequest,
    request: Request,
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> KeyOut:
    try:
        rec = pmac_service.rotate_key(note=body.note.strip(), explicit_key_id=body.key_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    sync_keys_metadata(db)
    write_audit(
        db,
        actor=admin.username,
        action="key.rotate",
        target=f"key_id={rec.key_id}",
        detail=f"fp={rec.fingerprint[:16]} note={rec.note!r}",
        ip_address=client_ip(request),
    )
    db.commit()
    row = db.get(EncryptionKey, rec.key_id)
    assert row is not None
    return _build_key_out(row, 0)


@router.post("/{key_id}/activate", response_model=KeyOut)
def activate_key(
    key_id: int,
    request: Request,
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> KeyOut:
    try:
        rec = pmac_service.set_active_key(key_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    sync_keys_metadata(db)
    write_audit(
        db,
        actor=admin.username,
        action="key.activate",
        target=f"key_id={rec.key_id}",
        detail=f"fp={rec.fingerprint[:16]}",
        ip_address=client_ip(request),
    )
    db.commit()
    cnt = int(
        db.scalar(select(func.count(ReleaseAsset.id)).where(ReleaseAsset.key_id == key_id)) or 0
    )
    row = db.get(EncryptionKey, key_id)
    assert row is not None
    return _build_key_out(row, cnt)


@router.get("/export-header")
def export_obfuscated_c_header(
    request: Request,
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> PlainTextResponse:
    """Download newly re-randomized obfuscated `pmac_key_gen.h` for building libpm_asset.so."""
    content = pmac_service.render_obfuscated_header()
    write_audit(
        db,
        actor=admin.username,
        action="key.export_header",
        target="pmac_key_gen.h",
        detail=f"active_key_id={pmac_service.get_active_key_id()}",
        ip_address=client_ip(request),
    )
    db.commit()
    return PlainTextResponse(
        content=content,
        media_type="text/x-c-header; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="pmac_key_gen.h"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/reencrypt/{version}", response_model=ReencryptReleaseResult)
def reencrypt_draft_release(
    version: str,
    body: ReencryptReleaseRequest,
    request: Request,
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> ReencryptReleaseResult:
    ver = validate_version(version)
    rel = db.scalar(select(Release).where(Release.version == ver))
    if rel is None:
        raise HTTPException(status_code=404, detail=f"Release '{ver}' not found")
    if rel.status != "draft":
        raise HTTPException(
            status_code=409,
            detail=f"Release '{ver}' is '{rel.status}' (immutable). Clone it to a new draft first.",
        )

    target_kid = body.target_key_id if body.target_key_id is not None else pmac_service.get_active_key_id()
    target_flags = 1 if body.mode == "head" else 0

    assets = db.scalars(select(ReleaseAsset).where(ReleaseAsset.release_id == rel.id)).all()
    reenc = 0
    skipped = 0
    for a in assets:
        if a.key_id == target_kid and a.flags == target_flags:
            skipped += 1
            continue
        try:
            meta = pmac_service.reencrypt_blob(
                a.blob_sha256,
                a.rel_path,
                target_key_id=target_kid,
                mode=body.mode,
                nonce_mode=body.nonce_mode,
            )
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(status_code=400, detail=f"{a.rel_path}: {exc}")
        a.key_id = meta.key_id
        a.flags = meta.flags
        a.plain_size = meta.plain_size
        a.plain_md5 = meta.plain_md5
        a.enc_size = meta.enc_size
        a.enc_md5 = meta.enc_md5
        a.nonce_hex = meta.nonce_hex
        a.blob_sha256 = meta.blob_sha256
        a.updated_at = utcnow()
        reenc += 1

    write_audit(
        db,
        actor=admin.username,
        action="key.reencrypt_release",
        target=ver,
        detail=f"target_key_id={target_kid} mode={body.mode} reencrypted={reenc} skipped={skipped}",
        ip_address=client_ip(request),
    )
    db.commit()
    return ReencryptReleaseResult(
        version=ver,
        target_key_id=target_kid,
        reencrypted=reenc,
        already_on_target=skipped,
        total_assets=len(assets),
    )
