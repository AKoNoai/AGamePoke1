"""Public & Player-Authenticated Game Client API (servers, notices, events, auth, giftcodes, mail)."""

from __future__ import annotations

import datetime as dt
import json
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..database import get_db
from ..liveops_schemas import (
    AnnouncementOut,
    ClaimMailResponse,
    GameEventOut,
    GameServerOut,
    GiftCodeRedeemRequest,
    GiftCodeRedeemResponse,
    PlayerLoginRequest,
    PlayerMailOut,
    PlayerOut,
    PlayerRegisterRequest,
    PlayerTokenResponse,
)
from ..models import (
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
    create_player_token,
    get_current_player,
    hash_password,
    verify_password,
)
from .liveops import _gen_uid

router = APIRouter(prefix="/api/game", tags=["game-client"])


def _as_utc(value: Optional[dt.datetime]) -> Optional[dt.datetime]:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=dt.timezone.utc)


def _in_window(now: dt.datetime, starts_at: Optional[dt.datetime], ends_at: Optional[dt.datetime]) -> bool:
    st = _as_utc(starts_at)
    en = _as_utc(ends_at)
    if st is not None and now < st:
        return False
    if en is not None and now > en:
        return False
    return True


def _scope_matches(scope: str, server_code: str) -> bool:
    s = (scope or "all").strip().lower()
    if not server_code or s in ("", "all", "*"):
        return True
    allowed = {x.strip().lower() for x in s.split(",") if x.strip()}
    return server_code.strip().lower() in allowed


# ---- Public discovery endpoints (no login required) ----

@router.get("/servers", response_model=List[GameServerOut])
def public_servers(
    channel: str = Query(default="prod", max_length=32),
    db: Session = Depends(get_db),
) -> List[GameServerOut]:
    rows = db.scalars(
        select(GameServer)
        .where(GameServer.channel == channel.strip().lower(), GameServer.status != "hidden")
        .order_by(GameServer.sort_order.desc(), GameServer.id.asc())
    ).all()
    return [GameServerOut.model_validate(r) for r in rows]


@router.get("/announcements", response_model=List[AnnouncementOut])
def public_announcements(
    server_code: str = Query(default="", max_length=32),
    db: Session = Depends(get_db),
) -> List[AnnouncementOut]:
    now = utcnow()
    rows = db.scalars(
        select(Announcement)
        .where(Announcement.is_active.is_(True))
        .order_by(Announcement.is_pinned.desc(), Announcement.priority.desc(), Announcement.id.desc())
    ).all()
    filtered = [
        AnnouncementOut.model_validate(r)
        for r in rows
        if _in_window(now, r.starts_at, r.ends_at) and _scope_matches(r.server_scope, server_code)
    ]
    return filtered


@router.get("/events", response_model=List[GameEventOut])
def public_events(
    server_code: str = Query(default="", max_length=32),
    db: Session = Depends(get_db),
) -> List[GameEventOut]:
    now = utcnow()
    rows = db.scalars(
        select(GameEvent)
        .where(GameEvent.status == "active")
        .order_by(GameEvent.priority.desc(), GameEvent.id.desc())
    ).all()
    return [
        GameEventOut.model_validate(r)
        for r in rows
        if _in_window(now, r.starts_at, r.ends_at) and _scope_matches(r.server_scope, server_code)
    ]


# ---- Player Authentication ----

@router.post("/auth/register", response_model=PlayerTokenResponse, status_code=201)
def player_register(body: PlayerRegisterRequest, db: Session = Depends(get_db)) -> PlayerTokenResponse:
    uname = body.username.strip()
    if db.scalar(select(PlayerAccount).where(PlayerAccount.username == uname)) is not None:
        raise HTTPException(status_code=409, detail="Username already registered")
    p = PlayerAccount(
        uid=_gen_uid(db),
        username=uname,
        password_hash=hash_password(body.password),
        nickname=body.nickname.strip() or uname,
        email=body.email.strip(),
        server_code=body.server_code.strip().upper(),
        last_login_at=utcnow(),
    )
    db.add(p)
    db.commit()
    db.refresh(p)
    tok, ttl = create_player_token(p)
    return PlayerTokenResponse(access_token=tok, expires_in=ttl, player=PlayerOut.model_validate(p))


@router.post("/auth/login", response_model=PlayerTokenResponse)
def player_login(body: PlayerLoginRequest, db: Session = Depends(get_db)) -> PlayerTokenResponse:
    p = db.scalar(select(PlayerAccount).where(PlayerAccount.username == body.username.strip()))
    if p is None or not verify_password(body.password, p.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")

    now = utcnow()
    if p.status == "banned":
        until = _as_utc(p.banned_until)
        if until is not None and now >= until:
            p.status = "active"
            p.ban_reason = ""
            p.banned_until = None
        else:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Account banned: {p.ban_reason or 'Violation'}",
            )

    p.last_login_at = now
    db.commit()
    db.refresh(p)
    tok, ttl = create_player_token(p)
    return PlayerTokenResponse(access_token=tok, expires_in=ttl, player=PlayerOut.model_validate(p))


@router.get("/auth/me", response_model=PlayerOut)
def player_me(player: PlayerAccount = Depends(get_current_player)) -> PlayerOut:
    return PlayerOut.model_validate(player)


# ---- Giftcode Redemption (atomic anti-race) ----

@router.post("/giftcodes/redeem", response_model=GiftCodeRedeemResponse)
def redeem_giftcode(
    body: GiftCodeRedeemRequest,
    request: Request,
    player: PlayerAccount = Depends(get_current_player),
    db: Session = Depends(get_db),
) -> GiftCodeRedeemResponse:
    code = body.code.strip().upper()
    gc = db.scalar(select(GiftCode).where(GiftCode.code == code))
    if gc is None or not gc.is_active:
        raise HTTPException(status_code=404, detail="Giftcode invalid or disabled")

    now = utcnow()
    exp = _as_utc(gc.expires_at)
    if exp is not None and now > exp:
        raise HTTPException(status_code=400, detail="Giftcode has expired")
    if not _scope_matches(gc.server_scope, player.server_code):
        raise HTTPException(status_code=400, detail=f"Giftcode is not valid for server {player.server_code}")

    used_by_player = int(
        db.scalar(
            select(func.count(GiftCodeRedemption.id)).where(
                GiftCodeRedemption.code_id == gc.id,
                GiftCodeRedemption.player_id == player.id,
            )
        )
        or 0
    )
    if used_by_player >= gc.per_player_limit:
        raise HTTPException(status_code=400, detail="You have already redeemed this giftcode")

    # Atomic conditional increment prevents concurrent over-redemption
    stmt = (
        update(GiftCode)
        .where(
            GiftCode.id == gc.id,
            GiftCode.is_active.is_(True),
            (GiftCode.max_uses == 0) | (GiftCode.used_count < GiftCode.max_uses),
        )
        .values(used_count=GiftCode.used_count + 1)
    )
    res = db.execute(stmt)
    if res.rowcount == 0:
        db.rollback()
        raise HTTPException(status_code=400, detail="Giftcode has reached its maximum redemptions")

    db.add(
        GiftCodeRedemption(
            code_id=gc.id,
            player_id=player.id,
            server_code=player.server_code,
            ip_address=client_ip(request),
            redeemed_at=now,
        )
    )
    mail = PlayerMail(
        player_id=player.id,
        title=f"Quà Giftcode: {gc.title or gc.code}",
        content=f"Bạn đã đổi thành công mã {gc.code}. Vui lòng nhận quà đính kèm!",
        attachments_json=gc.rewards_json,
        sender="Hệ thống Giftcode",
        expires_at=now + dt.timedelta(days=30),
        created_at=now,
    )
    db.add(mail)
    db.commit()
    db.refresh(mail)

    return GiftCodeRedeemResponse(
        code=gc.code,
        title=gc.title,
        rewards=json.loads(gc.rewards_json),
        mail_id=mail.id,
        message="Đổi mã thành công! Quà đã được gửi vào Hộp thư.",
    )


# ---- Player Mailbox ----

@router.get("/mail", response_model=List[PlayerMailOut])
def player_list_mail(
    player: PlayerAccount = Depends(get_current_player),
    db: Session = Depends(get_db),
) -> List[PlayerMailOut]:
    now = utcnow()
    rows = db.scalars(
        select(PlayerMail)
        .where(PlayerMail.player_id == player.id)
        .order_by(PlayerMail.id.desc())
        .limit(100)
    ).all()
    valid = [
        PlayerMailOut.model_validate(m)
        for m in rows
        if _as_utc(m.expires_at) is None or now <= _as_utc(m.expires_at)  # type: ignore[operator]
    ]
    return valid


@router.post("/mail/{mail_id}/claim", response_model=ClaimMailResponse)
def player_claim_mail(
    mail_id: int,
    player: PlayerAccount = Depends(get_current_player),
    db: Session = Depends(get_db),
) -> ClaimMailResponse:
    mail = db.scalar(
        select(PlayerMail).where(PlayerMail.id == mail_id, PlayerMail.player_id == player.id)
    )
    if mail is None:
        raise HTTPException(status_code=404, detail="Mail not found")

    now = utcnow()
    exp = _as_utc(mail.expires_at)
    if exp is not None and now > exp:
        raise HTTPException(status_code=400, detail="Mail has expired")

    rewards = json.loads(mail.attachments_json or "[]")
    res = db.execute(
        update(PlayerMail)
        .where(
            PlayerMail.id == mail.id,
            PlayerMail.player_id == player.id,
            PlayerMail.is_claimed.is_(False),
        )
        .values(is_claimed=True, is_read=True, claimed_at=now)
    )
    if res.rowcount == 0:
        return ClaimMailResponse(
            mail_id=mail.id,
            rewards=rewards,
            diamonds=player.diamonds,
            gold=player.gold,
            already_claimed=True,
        )

    # Auto-credit standard currency items (diamond/diamonds, gold)
    items = rewards if isinstance(rewards, list) else [rewards]
    dia_add = 0
    gold_add = 0
    for it in items:
        if not isinstance(it, dict):
            continue
        item_id = str(it.get("item_id", "")).lower()
        qty = int(it.get("qty", 0) or 0)
        if qty <= 0:
            continue
        if item_id in ("diamond", "diamonds", "kc"):
            dia_add += qty
        elif item_id in ("gold", "coin", "coins", "vang"):
            gold_add += qty

    if dia_add:
        player.diamonds += dia_add
    if gold_add:
        player.gold += gold_add
    db.commit()
    db.refresh(player)

    return ClaimMailResponse(
        mail_id=mail.id,
        rewards=rewards,
        diamonds=player.diamonds,
        gold=player.gold,
        already_claimed=False,
    )
