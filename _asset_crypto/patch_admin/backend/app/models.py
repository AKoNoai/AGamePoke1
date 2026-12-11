"""Relational schema for Patch/CDN releases, deduplicated PMAC assets, keys, and audit logs."""

from __future__ import annotations

import datetime as dt
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class AdminUser(Base):
    __tablename__ = "admin_users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    # Roles: "admin" (full incl. key rotate & user mgmt), "operator" (upload/publish/rollback), "viewer" (read-only)
    role: Mapped[str] = mapped_column(String(24), nullable=False, default="admin")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    last_login_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class EncryptionKey(Base):
    """Metadata only! Actual 256-bit secret key material lives solely in keyring JSON on disk."""

    __tablename__ = "encryption_keys"

    key_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)  # SHA-256 hex of key bytes
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    note: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Release(Base):
    __tablename__ = "releases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    # Status: "draft" (mutable) | "published" (immutable) | "archived" (immutable, rollbackable)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft", index=True)
    min_client_version: Mapped[str] = mapped_column(String(64), nullable=False, default="69.0.0")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    parent_version: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    file_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_plain_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    total_enc_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    published_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    assets: Mapped[list["ReleaseAsset"]] = relationship(
        back_populates="release",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Channel(Base):
    """Named distribution channels (e.g. 'prod', 'staging', 'beta') pointing to a published Release."""

    __tablename__ = "channels"

    name: Mapped[str] = mapped_column(String(32), primary_key=True)
    description: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    active_release_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("releases.id", ondelete="SET NULL"), nullable=True
    )
    previous_release_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("releases.id", ondelete="SET NULL"), nullable=True
    )
    updated_by: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    active_release: Mapped[Optional[Release]] = relationship(foreign_keys=[active_release_id])
    previous_release: Mapped[Optional[Release]] = relationship(foreign_keys=[previous_release_id])


class ReleaseAsset(Base):
    """One asset entry inside a release, pointing to a deduplicated content-addressed blob."""

    __tablename__ = "release_assets"
    __table_args__ = (
        UniqueConstraint("release_id", "rel_path", name="uq_release_asset_path"),
        Index("ix_release_asset_blob", "blob_sha256"),
        Index("ix_release_asset_key", "key_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    release_id: Mapped[int] = mapped_column(
        ForeignKey("releases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    rel_path: Mapped[str] = mapped_column(String(512), nullable=False)
    key_id: Mapped[int] = mapped_column(Integer, nullable=False)
    flags: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # 0=full, 1=head-16k
    plain_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    plain_md5: Mapped[str] = mapped_column(String(32), nullable=False)
    enc_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    enc_md5: Mapped[str] = mapped_column(String(32), nullable=False)
    nonce_hex: Mapped[str] = mapped_column(String(24), nullable=False)
    blob_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    release: Mapped[Release] = relationship(back_populates="assets")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    target: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    ip_address: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)


# ---------------------------------------------------------------------------
# Phase 2: LiveOps & GM Management Models
# ---------------------------------------------------------------------------


class GameServer(Base):
    __tablename__ = "game_servers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    server_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    host: Mapped[str] = mapped_column(String(256), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False, default=9000)
    channel: Mapped[str] = mapped_column(String(32), nullable=False, default="prod", index=True)
    # online | maintenance | full | hidden
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="online")
    # none | new | hot | recommend
    badge: Mapped[str] = mapped_column(String(24), nullable=False, default="none")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    online_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_players: Mapped[int] = mapped_column(Integer, nullable=False, default=5000)
    maintenance_message: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    opened_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Announcement(Base):
    __tablename__ = "announcements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # notice | event | maintenance | urgent
    category: Mapped[str] = mapped_column(String(24), nullable=False, default="notice")
    server_scope: Mapped[str] = mapped_column(String(256), nullable=False, default="all")
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    starts_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    ends_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="admin")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class PlayerAccount(Base):
    __tablename__ = "player_accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    uid: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    nickname: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    email: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    server_code: Mapped[str] = mapped_column(String(32), nullable=False, default="S1", index=True)
    level: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    vip_level: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    diamonds: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    gold: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    # active | banned
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active", index=True)
    ban_reason: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    banned_until: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    last_login_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class GiftCode(Base):
    __tablename__ = "gift_codes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    batch_tag: Mapped[str] = mapped_column(String(64), nullable=False, default="", index=True)
    rewards_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    max_uses: Mapped[int] = mapped_column(Integer, nullable=False, default=1)  # 0 = unlimited
    used_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    per_player_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    server_scope: Mapped[str] = mapped_column(String(256), nullable=False, default="all")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    expires_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="admin")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class GiftCodeRedemption(Base):
    __tablename__ = "gift_code_redemptions"
    __table_args__ = (Index("ix_gc_redeem_code_player", "code_id", "player_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code_id: Mapped[int] = mapped_column(
        ForeignKey("gift_codes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    player_id: Mapped[int] = mapped_column(
        ForeignKey("player_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    server_code: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    ip_address: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    redeemed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class GameEvent(Base):
    __tablename__ = "game_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    # top_power | login_bonus | x2_drop | recharge | gacha_rate_up | custom
    event_type: Mapped[str] = mapped_column(String(32), nullable=False, default="custom")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    config_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    server_scope: Mapped[str] = mapped_column(String(256), nullable=False, default="all")
    # draft | active | paused | ended
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft", index=True)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    starts_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    ends_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="admin")
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class PlayerMail(Base):
    __tablename__ = "player_mails"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[int] = mapped_column(
        ForeignKey("player_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    attachments_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    sender: Mapped[str] = mapped_column(String(64), nullable=False, default="Hệ thống GM")
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_claimed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    claimed_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)


class PlayerMonster(Base):
    """Server-authoritative monster roster owned by a player account."""

    __tablename__ = "player_monsters"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[int] = mapped_column(
        ForeignKey("player_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    species_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    nickname: Mapped[str] = mapped_column(String(64), nullable=False)
    element: Mapped[str] = mapped_column(String(16), nullable=False)  # fire | water | grass | electric | light
    rarity: Mapped[str] = mapped_column(String(8), nullable=False)    # R | SR | SSR | UR
    level: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    exp: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    hp: Mapped[int] = mapped_column(Integer, nullable=False)
    atk: Mapped[int] = mapped_column(Integer, nullable=False)
    defense: Mapped[int] = mapped_column(Integer, nullable=False)
    speed: Mapped[int] = mapped_column(Integer, nullable=False)
    is_in_team: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
