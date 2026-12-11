"""Pydantic v2 schemas for Phase 2 LiveOps & GM management modules."""

from __future__ import annotations

import datetime as dt
import json
from typing import Any, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _check_json_str(value: str, *, allow_types: tuple = (list, dict)) -> str:
    txt = value.strip() or ("[]" if list in allow_types else "{}")
    try:
        parsed = json.loads(txt)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON: {exc.msg}") from exc
    if not isinstance(parsed, allow_types):
        names = "/".join(t.__name__ for t in allow_types)
        raise ValueError(f"JSON root must be {names}")
    return json.dumps(parsed, ensure_ascii=False)


# ---- Game Servers ----

class GameServerCreate(BaseModel):
    server_code: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=128)
    host: str = Field(min_length=1, max_length=256)
    port: int = Field(default=9000, ge=1, le=65535)
    channel: str = Field(default="prod", min_length=1, max_length=32, pattern=r"^[a-z0-9_-]+$")
    status: Literal["online", "maintenance", "full", "hidden"] = "online"
    badge: Literal["none", "new", "hot", "recommend"] = "none"
    sort_order: int = 0
    online_count: int = Field(default=0, ge=0)
    max_players: int = Field(default=5000, ge=1)
    maintenance_message: str = Field(default="", max_length=512)


class GameServerUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=128)
    host: Optional[str] = Field(default=None, min_length=1, max_length=256)
    port: Optional[int] = Field(default=None, ge=1, le=65535)
    channel: Optional[str] = Field(default=None, min_length=1, max_length=32, pattern=r"^[a-z0-9_-]+$")
    status: Optional[Literal["online", "maintenance", "full", "hidden"]] = None
    badge: Optional[Literal["none", "new", "hot", "recommend"]] = None
    sort_order: Optional[int] = None
    online_count: Optional[int] = Field(default=None, ge=0)
    max_players: Optional[int] = Field(default=None, ge=1)
    maintenance_message: Optional[str] = Field(default=None, max_length=512)


class GameServerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    server_code: str
    name: str
    host: str
    port: int
    channel: str
    status: str
    badge: str
    sort_order: int
    online_count: int
    max_players: int
    maintenance_message: str
    opened_at: dt.datetime
    updated_at: dt.datetime


# ---- Announcements ----

class AnnouncementCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=12000)
    category: Literal["notice", "event", "maintenance", "urgent"] = "notice"
    server_scope: str = Field(default="all", min_length=1, max_length=256)
    priority: int = 0
    is_pinned: bool = False
    is_active: bool = True
    starts_at: Optional[dt.datetime] = None
    ends_at: Optional[dt.datetime] = None


class AnnouncementUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    content: Optional[str] = Field(default=None, min_length=1, max_length=12000)
    category: Optional[Literal["notice", "event", "maintenance", "urgent"]] = None
    server_scope: Optional[str] = Field(default=None, min_length=1, max_length=256)
    priority: Optional[int] = None
    is_pinned: Optional[bool] = None
    is_active: Optional[bool] = None
    starts_at: Optional[dt.datetime] = None
    ends_at: Optional[dt.datetime] = None


class AnnouncementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    content: str
    category: str
    server_scope: str
    priority: int
    is_pinned: bool
    is_active: bool
    starts_at: Optional[dt.datetime] = None
    ends_at: Optional[dt.datetime] = None
    created_by: str
    created_at: dt.datetime
    updated_at: dt.datetime


# ---- Giftcodes ----

class GiftCodeCreate(BaseModel):
    code: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    title: str = Field(default="", max_length=160)
    batch_tag: str = Field(default="", max_length=64)
    rewards_json: str = '[{"item_id": "diamond", "qty": 500}]'
    max_uses: int = Field(default=0, ge=0)  # 0 = unlimited
    per_player_limit: int = Field(default=1, ge=1, le=100)
    server_scope: str = Field(default="all", min_length=1, max_length=256)
    is_active: bool = True
    expires_at: Optional[dt.datetime] = None

    @field_validator("rewards_json")
    @classmethod
    def _val_rewards(cls, v: str) -> str:
        return _check_json_str(v, allow_types=(list, dict))


class GiftCodeBatchRequest(BaseModel):
    prefix: str = Field(default="PM", min_length=1, max_length=16, pattern=r"^[A-Za-z0-9_-]+$")
    count: int = Field(ge=1, le=500)
    random_length: int = Field(default=8, ge=4, le=16)
    title: str = Field(default="", max_length=160)
    batch_tag: str = Field(default="", max_length=64)
    rewards_json: str = '[{"item_id": "diamond", "qty": 500}]'
    max_uses: int = Field(default=1, ge=0)
    per_player_limit: int = Field(default=1, ge=1, le=10)
    server_scope: str = Field(default="all", min_length=1, max_length=256)
    expires_at: Optional[dt.datetime] = None

    @field_validator("rewards_json")
    @classmethod
    def _val_rewards(cls, v: str) -> str:
        return _check_json_str(v, allow_types=(list, dict))


class GiftCodeToggle(BaseModel):
    is_active: bool


class GiftCodeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: str
    title: str
    batch_tag: str
    rewards_json: str
    max_uses: int
    used_count: int
    per_player_limit: int
    server_scope: str
    is_active: bool
    expires_at: Optional[dt.datetime] = None
    created_by: str
    created_at: dt.datetime


class GiftCodeListResponse(BaseModel):
    total: int
    page: int
    page_size: int
    items: List[GiftCodeOut]


class GiftCodeBatchResponse(BaseModel):
    batch_tag: str
    created: int
    codes: List[str]


class GiftCodeRedeemRequest(BaseModel):
    code: str = Field(min_length=3, max_length=64)


class GiftCodeRedeemResponse(BaseModel):
    code: str
    title: str
    rewards: Any
    mail_id: int
    message: str


# ---- Game Events ----

class GameEventCreate(BaseModel):
    event_key: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")
    title: str = Field(min_length=1, max_length=200)
    event_type: Literal["top_power", "login_bonus", "x2_drop", "recharge", "gacha_rate_up", "custom"] = "custom"
    description: str = Field(default="", max_length=4000)
    config_json: str = "{}"
    server_scope: str = Field(default="all", min_length=1, max_length=256)
    status: Literal["draft", "active", "paused", "ended"] = "draft"
    priority: int = 0
    starts_at: Optional[dt.datetime] = None
    ends_at: Optional[dt.datetime] = None

    @field_validator("config_json")
    @classmethod
    def _val_cfg(cls, v: str) -> str:
        return _check_json_str(v, allow_types=(dict, list))


class GameEventUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    event_type: Optional[Literal["top_power", "login_bonus", "x2_drop", "recharge", "gacha_rate_up", "custom"]] = None
    description: Optional[str] = Field(default=None, max_length=4000)
    config_json: Optional[str] = None
    server_scope: Optional[str] = Field(default=None, min_length=1, max_length=256)
    status: Optional[Literal["draft", "active", "paused", "ended"]] = None
    priority: Optional[int] = None
    starts_at: Optional[dt.datetime] = None
    ends_at: Optional[dt.datetime] = None

    @field_validator("config_json")
    @classmethod
    def _val_cfg(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        return _check_json_str(v, allow_types=(dict, list))


class GameEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    event_key: str
    title: str
    event_type: str
    description: str
    config_json: str
    server_scope: str
    status: str
    priority: int
    starts_at: Optional[dt.datetime] = None
    ends_at: Optional[dt.datetime] = None
    created_by: str
    updated_at: dt.datetime


# ---- Players & Mail ----

class PlayerRegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")
    password: str = Field(min_length=6, max_length=128)
    nickname: str = Field(default="", max_length=64)
    email: str = Field(default="", max_length=128)
    server_code: str = Field(default="S1", min_length=1, max_length=32)


class PlayerLoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class PlayerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    uid: str
    username: str
    nickname: str
    email: str
    server_code: str
    level: int
    vip_level: int
    diamonds: int
    gold: int
    status: str
    ban_reason: str
    banned_until: Optional[dt.datetime] = None
    created_at: dt.datetime
    last_login_at: Optional[dt.datetime] = None


class PlayerTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    player: PlayerOut


class PlayerListResponse(BaseModel):
    total: int
    page: int
    page_size: int
    items: List[PlayerOut]


class PlayerBanRequest(BaseModel):
    reason: str = Field(default="", max_length=512)
    duration_hours: Optional[int] = Field(default=None, ge=1, le=87600)  # None = permanent


class PlayerAdjustRequest(BaseModel):
    nickname: Optional[str] = Field(default=None, max_length=64)
    server_code: Optional[str] = Field(default=None, max_length=32)
    level: Optional[int] = Field(default=None, ge=1, le=9999)
    vip_level: Optional[int] = Field(default=None, ge=0, le=99)
    diamonds_delta: int = 0
    gold_delta: int = 0


class SendMailRequest(BaseModel):
    target_mode: Literal["single", "server", "all"] = "single"
    player_uid: Optional[str] = Field(default=None, max_length=32)
    server_code: Optional[str] = Field(default=None, max_length=32)
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=8000)
    attachments_json: str = "[]"
    sender: str = Field(default="Hệ thống GM", min_length=1, max_length=64)
    expires_days: Optional[int] = Field(default=30, ge=1, le=365)

    @field_validator("attachments_json")
    @classmethod
    def _val_att(cls, v: str) -> str:
        return _check_json_str(v, allow_types=(list, dict))


class SendMailResponse(BaseModel):
    delivered_count: int
    target_mode: str
    title: str


class PlayerMailOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    player_id: int
    title: str
    content: str
    attachments_json: str
    sender: str
    is_read: bool
    is_claimed: bool
    claimed_at: Optional[dt.datetime] = None
    expires_at: Optional[dt.datetime] = None
    created_at: dt.datetime


class ClaimMailResponse(BaseModel):
    mail_id: int
    rewards: Any
    diamonds: int
    gold: int
    already_claimed: bool = False


class LiveOpsSummary(BaseModel):
    total_servers: int
    online_servers: int
    total_online_players: int
    active_announcements: int
    active_giftcodes: int
    total_redemptions: int
    active_events: int
    total_players: int
    banned_players: int
    unclaimed_mails: int
