"""Admin / GM LiveOps endpoints: Servers, Announcements, Giftcodes, Events, Players & Mail."""

from __future__ import annotations

import csv
import datetime as dt
import io
import secrets
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..liveops_schemas import (
    AnnouncementCreate,
    AnnouncementOut,
    AnnouncementUpdate,
    GameEventCreate,
    GameEventOut,
    GameEventUpdate,
    GameServerCreate,
    GameServerOut,
    GameServerUpdate,
    GiftCodeBatchRequest,
    GiftCodeBatchResponse,
    GiftCodeCreate,
    GiftCodeListResponse,
    GiftCodeOut,
    GiftCodeToggle,
    LiveOpsSummary,
    PlayerAdjustRequest,
    PlayerBanRequest,
    PlayerListResponse,
    PlayerMailOut,
    PlayerOut,
    PlayerRegisterRequest,
    SendMailRequest,
    SendMailResponse,
)
from ..models import (
    AdminUser,
    Announcement,
    GameEvent,
    GameServer,
    GiftCode,
    GiftCodeRedemption,
    PlayerAccount,
    PlayerMail,
    utcnow,
)
from ..security import (
    client_ip,
    hash_password,
    require_admin,
    require_operator,
    require_viewer,
    write_audit,
)

router = APIRouter(prefix="/api/liveops", tags=["liveops"])

_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _gen_uid(db: Session) -> str:
    for _ in range(20):
        candidate = f"PM{100000 + secrets.randbelow(900000)}"
        if db.scalar(select(PlayerAccount.id).where(PlayerAccount.uid == candidate)) is None:
            return candidate
    return f"PM{secrets.token_hex(4).upper()}"


# ---- Summary ----

@router.get("/summary", response_model=LiveOpsSummary)
def get_liveops_summary(
    _user: AdminUser = Depends(require_viewer),
    db: Session = Depends(get_db),
) -> LiveOpsSummary:
    total_srv = int(db.scalar(select(func.count(GameServer.id))) or 0)
    online_srv = int(db.scalar(select(func.count(GameServer.id)).where(GameServer.status == "online")) or 0)
    ccu = int(db.scalar(select(func.coalesce(func.sum(GameServer.online_count), 0))) or 0)
    act_ann = int(db.scalar(select(func.count(Announcement.id)).where(Announcement.is_active.is_(True))) or 0)
    act_gc = int(db.scalar(select(func.count(GiftCode.id)).where(GiftCode.is_active.is_(True))) or 0)
    redemptions = int(db.scalar(select(func.count(GiftCodeRedemption.id))) or 0)
    act_ev = int(db.scalar(select(func.count(GameEvent.id)).where(GameEvent.status == "active")) or 0)
    total_pl = int(db.scalar(select(func.count(PlayerAccount.id))) or 0)
    banned_pl = int(db.scalar(select(func.count(PlayerAccount.id)).where(PlayerAccount.status == "banned")) or 0)
    unclaimed = int(db.scalar(select(func.count(PlayerMail.id)).where(PlayerMail.is_claimed.is_(False))) or 0)
    return LiveOpsSummary(
        total_servers=total_srv,
        online_servers=online_srv,
        total_online_players=ccu,
        active_announcements=act_ann,
        active_giftcodes=act_gc,
        total_redemptions=redemptions,
        active_events=act_ev,
        total_players=total_pl,
        banned_players=banned_pl,
        unclaimed_mails=unclaimed,
    )


# ---- Game Servers ----

@router.get("/servers", response_model=List[GameServerOut])
def list_servers(
    _user: AdminUser = Depends(require_viewer),
    db: Session = Depends(get_db),
) -> List[GameServerOut]:
    rows = db.scalars(
        select(GameServer).order_by(GameServer.sort_order.desc(), GameServer.id.asc())
    ).all()
    return [GameServerOut.model_validate(r) for r in rows]


@router.post("/servers", response_model=GameServerOut, status_code=201)
def create_server(
    body: GameServerCreate,
    request: Request,
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> GameServerOut:
    code = body.server_code.strip().upper()
    if db.scalar(select(GameServer).where(GameServer.server_code == code)) is not None:
        raise HTTPException(status_code=409, detail=f"Server code '{code}' already exists")
    srv = GameServer(
        server_code=code,
        name=body.name.strip(),
        host=body.host.strip(),
        port=body.port,
        channel=body.channel.strip().lower(),
        status=body.status,
        badge=body.badge,
        sort_order=body.sort_order,
        online_count=body.online_count,
        max_players=body.max_players,
        maintenance_message=body.maintenance_message.strip(),
    )
    db.add(srv)
    write_audit(
        db,
        actor=user.username,
        action="liveops.server_create",
        target=code,
        detail=f"{srv.name} ({srv.host}:{srv.port}, status={srv.status})",
        ip_address=client_ip(request),
    )
    db.commit()
    db.refresh(srv)
    return GameServerOut.model_validate(srv)


@router.patch("/servers/{server_id}", response_model=GameServerOut)
def update_server(
    server_id: int,
    body: GameServerUpdate,
    request: Request,
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> GameServerOut:
    srv = db.get(GameServer, server_id)
    if srv is None:
        raise HTTPException(status_code=404, detail="Server not found")
    data = body.model_dump(exclude_unset=True)
    for k, v in data.items():
        setattr(srv, k, v.strip() if isinstance(v, str) else v)
    srv.updated_at = utcnow()
    write_audit(
        db,
        actor=user.username,
        action="liveops.server_update",
        target=srv.server_code,
        detail=f"status={srv.status} badge={srv.badge} host={srv.host}:{srv.port}",
        ip_address=client_ip(request),
    )
    db.commit()
    db.refresh(srv)
    return GameServerOut.model_validate(srv)


@router.delete("/servers/{server_id}", status_code=204)
def delete_server(
    server_id: int,
    request: Request,
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> None:
    srv = db.get(GameServer, server_id)
    if srv is None:
        raise HTTPException(status_code=404, detail="Server not found")
    write_audit(
        db,
        actor=admin.username,
        action="liveops.server_delete",
        target=srv.server_code,
        ip_address=client_ip(request),
    )
    db.delete(srv)
    db.commit()


# ---- Announcements ----

@router.get("/announcements", response_model=List[AnnouncementOut])
def list_announcements(
    _user: AdminUser = Depends(require_viewer),
    db: Session = Depends(get_db),
) -> List[AnnouncementOut]:
    rows = db.scalars(
        select(Announcement).order_by(
            Announcement.is_pinned.desc(), Announcement.priority.desc(), Announcement.id.desc()
        )
    ).all()
    return [AnnouncementOut.model_validate(r) for r in rows]


@router.post("/announcements", response_model=AnnouncementOut, status_code=201)
def create_announcement(
    body: AnnouncementCreate,
    request: Request,
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> AnnouncementOut:
    ann = Announcement(
        title=body.title.strip(),
        content=body.content.strip(),
        category=body.category,
        server_scope=body.server_scope.strip() or "all",
        priority=body.priority,
        is_pinned=body.is_pinned,
        is_active=body.is_active,
        starts_at=body.starts_at,
        ends_at=body.ends_at,
        created_by=user.username,
    )
    db.add(ann)
    db.flush()
    write_audit(
        db,
        actor=user.username,
        action="liveops.announcement_create",
        target=f"#{ann.id}",
        detail=f"{ann.category}: {ann.title[:80]}",
        ip_address=client_ip(request),
    )
    db.commit()
    db.refresh(ann)
    return AnnouncementOut.model_validate(ann)


@router.patch("/announcements/{ann_id}", response_model=AnnouncementOut)
def update_announcement(
    ann_id: int,
    body: AnnouncementUpdate,
    request: Request,
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> AnnouncementOut:
    ann = db.get(Announcement, ann_id)
    if ann is None:
        raise HTTPException(status_code=404, detail="Announcement not found")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(ann, k, v.strip() if isinstance(v, str) else v)
    ann.updated_at = utcnow()
    write_audit(
        db,
        actor=user.username,
        action="liveops.announcement_update",
        target=f"#{ann.id}",
        detail=f"active={ann.is_active} pinned={ann.is_pinned}",
        ip_address=client_ip(request),
    )
    db.commit()
    db.refresh(ann)
    return AnnouncementOut.model_validate(ann)


@router.delete("/announcements/{ann_id}", status_code=204)
def delete_announcement(
    ann_id: int,
    request: Request,
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> None:
    ann = db.get(Announcement, ann_id)
    if ann is None:
        raise HTTPException(status_code=404, detail="Announcement not found")
    write_audit(
        db,
        actor=user.username,
        action="liveops.announcement_delete",
        target=f"#{ann.id}",
        detail=ann.title[:80],
        ip_address=client_ip(request),
    )
    db.delete(ann)
    db.commit()


# ---- Giftcodes ----

@router.get("/giftcodes", response_model=GiftCodeListResponse)
def list_giftcodes(
    q: str = Query(default="", max_length=64),
    batch_tag: str = Query(default="", max_length=64),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    _user: AdminUser = Depends(require_viewer),
    db: Session = Depends(get_db),
) -> GiftCodeListResponse:
    stmt = select(GiftCode)
    if q.strip():
        pat = f"%{q.strip()}%"
        stmt = stmt.where(or_(GiftCode.code.ilike(pat), GiftCode.title.ilike(pat)))
    if batch_tag.strip():
        stmt = stmt.where(GiftCode.batch_tag == batch_tag.strip())

    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(
        stmt.order_by(GiftCode.id.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return GiftCodeListResponse(
        total=total,
        page=page,
        page_size=page_size,
        items=[GiftCodeOut.model_validate(r) for r in rows],
    )


@router.post("/giftcodes", response_model=GiftCodeOut, status_code=201)
def create_giftcode(
    body: GiftCodeCreate,
    request: Request,
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> GiftCodeOut:
    code = body.code.strip().upper()
    if db.scalar(select(GiftCode).where(GiftCode.code == code)) is not None:
        raise HTTPException(status_code=409, detail=f"Giftcode '{code}' already exists")
    gc = GiftCode(
        code=code,
        title=body.title.strip() or code,
        batch_tag=body.batch_tag.strip(),
        rewards_json=body.rewards_json,
        max_uses=body.max_uses,
        per_player_limit=body.per_player_limit,
        server_scope=body.server_scope.strip() or "all",
        is_active=body.is_active,
        expires_at=body.expires_at,
        created_by=user.username,
    )
    db.add(gc)
    write_audit(
        db,
        actor=user.username,
        action="liveops.giftcode_create",
        target=code,
        detail=f"max_uses={gc.max_uses} scope={gc.server_scope}",
        ip_address=client_ip(request),
    )
    db.commit()
    db.refresh(gc)
    return GiftCodeOut.model_validate(gc)


@router.post("/giftcodes/batch", response_model=GiftCodeBatchResponse, status_code=201)
def generate_giftcode_batch(
    body: GiftCodeBatchRequest,
    request: Request,
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> GiftCodeBatchResponse:
    prefix = body.prefix.strip().upper()
    tag = body.batch_tag.strip() or f"{prefix}_{utcnow().strftime('%Y%m%d_%H%M%S')}"
    existing = set(db.scalars(select(GiftCode.code)).all())
    generated: List[str] = []

    attempts = 0
    max_attempts = body.count * 20
    while len(generated) < body.count and attempts < max_attempts:
        attempts += 1
        suffix = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(body.random_length))
        code = f"{prefix}{suffix}"
        if code in existing:
            continue
        existing.add(code)
        generated.append(code)

    if len(generated) < body.count:
        raise HTTPException(status_code=500, detail="Could not generate enough unique giftcodes")

    now = utcnow()
    db.bulk_insert_mappings(
        GiftCode,
        [
            {
                "code": c,
                "title": body.title.strip() or f"Batch {tag}",
                "batch_tag": tag,
                "rewards_json": body.rewards_json,
                "max_uses": body.max_uses,
                "used_count": 0,
                "per_player_limit": body.per_player_limit,
                "server_scope": body.server_scope.strip() or "all",
                "is_active": True,
                "expires_at": body.expires_at,
                "created_by": user.username,
                "created_at": now,
            }
            for c in generated
        ],
    )
    write_audit(
        db,
        actor=user.username,
        action="liveops.giftcode_batch",
        target=tag,
        detail=f"count={len(generated)} prefix={prefix} max_uses={body.max_uses}",
        ip_address=client_ip(request),
    )
    db.commit()
    return GiftCodeBatchResponse(batch_tag=tag, created=len(generated), codes=generated)


@router.patch("/giftcodes/{code_id}/toggle", response_model=GiftCodeOut)
def toggle_giftcode(
    code_id: int,
    body: GiftCodeToggle,
    request: Request,
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> GiftCodeOut:
    gc = db.get(GiftCode, code_id)
    if gc is None:
        raise HTTPException(status_code=404, detail="Giftcode not found")
    gc.is_active = body.is_active
    write_audit(
        db,
        actor=user.username,
        action="liveops.giftcode_toggle",
        target=gc.code,
        detail=f"is_active={gc.is_active}",
        ip_address=client_ip(request),
    )
    db.commit()
    db.refresh(gc)
    return GiftCodeOut.model_validate(gc)


@router.delete("/giftcodes/{code_id}", status_code=204)
def delete_giftcode(
    code_id: int,
    request: Request,
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> None:
    gc = db.get(GiftCode, code_id)
    if gc is None:
        raise HTTPException(status_code=404, detail="Giftcode not found")
    write_audit(
        db,
        actor=user.username,
        action="liveops.giftcode_delete",
        target=gc.code,
        ip_address=client_ip(request),
    )
    db.delete(gc)
    db.commit()


@router.get("/giftcodes/export.csv")
def export_giftcodes_csv(
    batch_tag: str = Query(default="", max_length=64),
    _user: AdminUser = Depends(require_viewer),
    db: Session = Depends(get_db),
) -> PlainTextResponse:
    stmt = select(GiftCode).order_by(GiftCode.id.desc())
    if batch_tag.strip():
        stmt = stmt.where(GiftCode.batch_tag == batch_tag.strip())
    rows = db.scalars(stmt.limit(10000)).all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["code", "title", "batch_tag", "max_uses", "used_count", "server_scope", "is_active", "expires_at", "rewards_json"])
    for r in rows:
        writer.writerow([
            r.code,
            r.title,
            r.batch_tag,
            r.max_uses,
            r.used_count,
            r.server_scope,
            r.is_active,
            r.expires_at.isoformat() if r.expires_at else "",
            r.rewards_json,
        ])
    fname = f"giftcodes_{batch_tag or 'all'}.csv"
    return PlainTextResponse(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"', "Cache-Control": "no-store"},
    )


# ---- Game Events ----

@router.get("/events", response_model=List[GameEventOut])
def list_events(
    _user: AdminUser = Depends(require_viewer),
    db: Session = Depends(get_db),
) -> List[GameEventOut]:
    rows = db.scalars(
        select(GameEvent).order_by(GameEvent.priority.desc(), GameEvent.id.desc())
    ).all()
    return [GameEventOut.model_validate(r) for r in rows]


@router.post("/events", response_model=GameEventOut, status_code=201)
def create_event(
    body: GameEventCreate,
    request: Request,
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> GameEventOut:
    ekey = body.event_key.strip()
    if db.scalar(select(GameEvent).where(GameEvent.event_key == ekey)) is not None:
        raise HTTPException(status_code=409, detail=f"Event key '{ekey}' already exists")
    ev = GameEvent(
        event_key=ekey,
        title=body.title.strip(),
        event_type=body.event_type,
        description=body.description.strip(),
        config_json=body.config_json,
        server_scope=body.server_scope.strip() or "all",
        status=body.status,
        priority=body.priority,
        starts_at=body.starts_at,
        ends_at=body.ends_at,
        created_by=user.username,
    )
    db.add(ev)
    write_audit(
        db,
        actor=user.username,
        action="liveops.event_create",
        target=ekey,
        detail=f"type={ev.event_type} status={ev.status}",
        ip_address=client_ip(request),
    )
    db.commit()
    db.refresh(ev)
    return GameEventOut.model_validate(ev)


@router.patch("/events/{event_id}", response_model=GameEventOut)
def update_event(
    event_id: int,
    body: GameEventUpdate,
    request: Request,
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> GameEventOut:
    ev = db.get(GameEvent, event_id)
    if ev is None:
        raise HTTPException(status_code=404, detail="Event not found")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(ev, k, v.strip() if isinstance(v, str) else v)
    ev.updated_at = utcnow()
    write_audit(
        db,
        actor=user.username,
        action="liveops.event_update",
        target=ev.event_key,
        detail=f"status={ev.status} scope={ev.server_scope}",
        ip_address=client_ip(request),
    )
    db.commit()
    db.refresh(ev)
    return GameEventOut.model_validate(ev)


@router.delete("/events/{event_id}", status_code=204)
def delete_event(
    event_id: int,
    request: Request,
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> None:
    ev = db.get(GameEvent, event_id)
    if ev is None:
        raise HTTPException(status_code=404, detail="Event not found")
    write_audit(
        db,
        actor=user.username,
        action="liveops.event_delete",
        target=ev.event_key,
        ip_address=client_ip(request),
    )
    db.delete(ev)
    db.commit()


# ---- Players & GM Mail ----

@router.get("/players", response_model=PlayerListResponse)
def list_players(
    q: str = Query(default="", max_length=64),
    server_code: str = Query(default="", max_length=32),
    status_filter: str = Query(default="", alias="status", max_length=16),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    _user: AdminUser = Depends(require_viewer),
    db: Session = Depends(get_db),
) -> PlayerListResponse:
    stmt = select(PlayerAccount)
    if q.strip():
        pat = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                PlayerAccount.username.ilike(pat),
                PlayerAccount.uid.ilike(pat),
                PlayerAccount.nickname.ilike(pat),
            )
        )
    if server_code.strip():
        stmt = stmt.where(PlayerAccount.server_code == server_code.strip().upper())
    if status_filter.strip():
        stmt = stmt.where(PlayerAccount.status == status_filter.strip().lower())

    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(
        stmt.order_by(PlayerAccount.id.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return PlayerListResponse(
        total=total,
        page=page,
        page_size=page_size,
        items=[PlayerOut.model_validate(r) for r in rows],
    )


@router.post("/players", response_model=PlayerOut, status_code=201)
def admin_create_player(
    body: PlayerRegisterRequest,
    request: Request,
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> PlayerOut:
    uname = body.username.strip()
    if db.scalar(select(PlayerAccount).where(PlayerAccount.username == uname)) is not None:
        raise HTTPException(status_code=409, detail=f"Player username '{uname}' already exists")
    p = PlayerAccount(
        uid=_gen_uid(db),
        username=uname,
        password_hash=hash_password(body.password),
        nickname=body.nickname.strip() or uname,
        email=body.email.strip(),
        server_code=body.server_code.strip().upper(),
    )
    db.add(p)
    write_audit(
        db,
        actor=user.username,
        action="liveops.player_create",
        target=p.uid,
        detail=f"username={p.username} server={p.server_code}",
        ip_address=client_ip(request),
    )
    db.commit()
    db.refresh(p)
    return PlayerOut.model_validate(p)


@router.post("/players/{player_id}/ban", response_model=PlayerOut)
def ban_player(
    player_id: int,
    body: PlayerBanRequest,
    request: Request,
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> PlayerOut:
    p = db.get(PlayerAccount, player_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Player not found")
    p.status = "banned"
    p.ban_reason = body.reason.strip() or "Vi phạm quy định"
    p.banned_until = (
        utcnow() + dt.timedelta(hours=body.duration_hours)
        if body.duration_hours is not None
        else None
    )
    write_audit(
        db,
        actor=user.username,
        action="liveops.player_ban",
        target=p.uid,
        detail=f"user={p.username} hours={body.duration_hours or 'permanent'} reason={p.ban_reason!r}",
        ip_address=client_ip(request),
    )
    db.commit()
    db.refresh(p)
    return PlayerOut.model_validate(p)


@router.post("/players/{player_id}/unban", response_model=PlayerOut)
def unban_player(
    player_id: int,
    request: Request,
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> PlayerOut:
    p = db.get(PlayerAccount, player_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Player not found")
    p.status = "active"
    p.ban_reason = ""
    p.banned_until = None
    write_audit(
        db,
        actor=user.username,
        action="liveops.player_unban",
        target=p.uid,
        detail=f"user={p.username}",
        ip_address=client_ip(request),
    )
    db.commit()
    db.refresh(p)
    return PlayerOut.model_validate(p)


@router.patch("/players/{player_id}", response_model=PlayerOut)
def adjust_player(
    player_id: int,
    body: PlayerAdjustRequest,
    request: Request,
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> PlayerOut:
    p = db.get(PlayerAccount, player_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Player not found")
    if body.nickname is not None:
        p.nickname = body.nickname.strip()
    if body.server_code is not None:
        p.server_code = body.server_code.strip().upper()
    if body.level is not None:
        p.level = body.level
    if body.vip_level is not None:
        p.vip_level = body.vip_level
    p.diamonds = max(0, p.diamonds + body.diamonds_delta)
    p.gold = max(0, p.gold + body.gold_delta)
    write_audit(
        db,
        actor=user.username,
        action="liveops.player_adjust",
        target=p.uid,
        detail=f"lv={p.level} vip={p.vip_level} d_dia={body.diamonds_delta} d_gold={body.gold_delta}",
        ip_address=client_ip(request),
    )
    db.commit()
    db.refresh(p)
    return PlayerOut.model_validate(p)


@router.get("/players/{player_id}/mails", response_model=List[PlayerMailOut])
def list_player_mails_admin(
    player_id: int,
    _user: AdminUser = Depends(require_viewer),
    db: Session = Depends(get_db),
) -> List[PlayerMailOut]:
    if db.get(PlayerAccount, player_id) is None:
        raise HTTPException(status_code=404, detail="Player not found")
    rows = db.scalars(
        select(PlayerMail)
        .where(PlayerMail.player_id == player_id)
        .order_by(PlayerMail.id.desc())
        .limit(100)
    ).all()
    return [PlayerMailOut.model_validate(r) for r in rows]


@router.post("/mail/send", response_model=SendMailResponse, status_code=201)
def send_gm_mail(
    body: SendMailRequest,
    request: Request,
    user: AdminUser = Depends(require_operator),
    db: Session = Depends(get_db),
) -> SendMailResponse:
    if body.target_mode == "single":
        if not body.player_uid:
            raise HTTPException(status_code=400, detail="player_uid is required when target_mode='single'")
        uid_or_name = body.player_uid.strip()
        target = db.scalar(
            select(PlayerAccount).where(
                or_(PlayerAccount.uid == uid_or_name, PlayerAccount.username == uid_or_name)
            )
        )
        if target is None:
            raise HTTPException(status_code=404, detail=f"Player '{uid_or_name}' not found")
        recipients = [target.id]
        target_label = target.uid
    elif body.target_mode == "server":
        if not body.server_code:
            raise HTTPException(status_code=400, detail="server_code is required when target_mode='server'")
        srv_code = body.server_code.strip().upper()
        recipients = list(
            db.scalars(select(PlayerAccount.id).where(PlayerAccount.server_code == srv_code)).all()
        )
        target_label = f"server:{srv_code}"
    else:
        recipients = list(db.scalars(select(PlayerAccount.id)).all())
        target_label = "all_players"

    now = utcnow()
    expires = now + dt.timedelta(days=body.expires_days) if body.expires_days else None
    if recipients:
        db.bulk_insert_mappings(
            PlayerMail,
            [
                {
                    "player_id": pid,
                    "title": body.title.strip(),
                    "content": body.content.strip(),
                    "attachments_json": body.attachments_json,
                    "sender": body.sender.strip(),
                    "is_read": False,
                    "is_claimed": False,
                    "claimed_at": None,
                    "expires_at": expires,
                    "created_at": now,
                }
                for pid in recipients
            ],
        )

    write_audit(
        db,
        actor=user.username,
        action="liveops.mail_send",
        target=target_label,
        detail=f"delivered={len(recipients)} title={body.title.strip()[:80]!r}",
        ip_address=client_ip(request),
    )
    db.commit()
    return SendMailResponse(
        delivered_count=len(recipients),
        target_mode=body.target_mode,
        title=body.title.strip(),
    )
