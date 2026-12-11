"""Dashboard overview metrics, channels listing, audit logs, and blob GC."""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Dict, List

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import engine, get_db
from ..models import AdminUser, AuditLog, Channel, Release, ReleaseAsset
from ..pmac_service import pmac_service
from ..schemas import (
    AuditLogListResponse,
    AuditLogOut,
    ChannelOut,
    DashboardStats,
    GcResult,
)
from ..security import client_ip, require_admin, require_viewer, write_audit
from .releases import channel_to_out

router = APIRouter(prefix="/api", tags=["dashboard"])


@router.get("/channels", response_model=List[ChannelOut])
def list_channels(
    _user: AdminUser = Depends(require_viewer),
    db: Session = Depends(get_db),
) -> List[ChannelOut]:
    rows = db.scalars(select(Channel).order_by(Channel.name)).all()
    return [channel_to_out(c) for c in rows]


@router.get("/dashboard/stats", response_model=DashboardStats)
def get_dashboard_stats(
    _user: AdminUser = Depends(require_viewer),
    db: Session = Depends(get_db),
) -> DashboardStats:
    keys = pmac_service.list_key_records()
    active_kid = pmac_service.get_active_key_id()

    total_rel = int(db.scalar(select(func.count(Release.id))) or 0)
    pub_rel = int(db.scalar(select(func.count(Release.id)).where(Release.status == "published")) or 0)
    draft_rel = int(db.scalar(select(func.count(Release.id)).where(Release.status == "draft")) or 0)

    total_refs, logical_bytes = db.execute(
        select(
            func.count(ReleaseAsset.id),
            func.coalesce(func.sum(ReleaseAsset.enc_size), 0),
        )
    ).one()
    total_refs = int(total_refs or 0)
    logical_bytes = int(logical_bytes or 0)

    unique_blobs, disk_bytes = pmac_service.disk_blob_stats()
    saved = max(0, logical_bytes - disk_bytes)

    channels = [channel_to_out(c) for c in db.scalars(select(Channel).order_by(Channel.name)).all()]

    # Extension breakdown from prod active release (or latest release if prod empty)
    prod = db.get(Channel, "prod")
    sample_rel_id = prod.active_release_id if (prod and prod.active_release_id) else db.scalar(
        select(Release.id).order_by(Release.created_at.desc()).limit(1)
    )
    ext_counts: Dict[str, int] = {}
    if sample_rel_id is not None:
        for (rp,) in db.execute(
            select(ReleaseAsset.rel_path).where(ReleaseAsset.release_id == sample_rel_id)
        ):
            ext = PurePosixPath(rp).suffix.lower() or "(none)"
            ext_counts[ext] = ext_counts.get(ext, 0) + 1
    ext_sorted = dict(sorted(ext_counts.items(), key=lambda kv: -kv[1])[:12])

    recent = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(12)).all()

    return DashboardStats(
        crypto_backend=pmac_service.backend_name,
        database_dialect=engine.dialect.name,
        active_key_id=active_kid,
        total_keys=len(keys),
        total_releases=total_rel,
        published_releases=pub_rel,
        draft_releases=draft_rel,
        total_asset_refs=total_refs,
        logical_enc_bytes=logical_bytes,
        unique_blobs=unique_blobs,
        disk_blob_bytes=disk_bytes,
        dedup_saved_bytes=saved,
        channels=channels,
        extension_breakdown=ext_sorted,
        recent_logs=[AuditLogOut.model_validate(x) for x in recent],
    )


@router.get("/audit-logs", response_model=AuditLogListResponse)
def list_audit_logs(
    action: str = Query(default="", max_length=64),
    actor: str = Query(default="", max_length=64),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    _user: AdminUser = Depends(require_viewer),
    db: Session = Depends(get_db),
) -> AuditLogListResponse:
    stmt = select(AuditLog)
    if action.strip():
        stmt = stmt.where(AuditLog.action.ilike(f"%{action.strip()}%"))
    if actor.strip():
        stmt = stmt.where(AuditLog.actor.ilike(f"%{actor.strip()}%"))

    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(
        stmt.order_by(AuditLog.id.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return AuditLogListResponse(
        total=total,
        page=page,
        page_size=page_size,
        items=[AuditLogOut.model_validate(x) for x in rows],
    )


@router.post("/storage/gc", response_model=GcResult)
def garbage_collect_blobs(
    request: Request,
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> GcResult:
    """Delete unreferenced blob files from disk (e.g. after deleting a draft release)."""
    referenced = db.scalars(select(ReleaseAsset.blob_sha256).distinct()).all()
    removed, freed, remaining = pmac_service.gc_orphans(referenced)
    write_audit(
        db,
        actor=admin.username,
        action="storage.gc",
        target=f"removed={removed}",
        detail=f"freed_bytes={freed} remaining={remaining}",
        ip_address=client_ip(request),
    )
    db.commit()
    return GcResult(removed_blobs=removed, freed_bytes=freed, remaining_blobs=remaining)
