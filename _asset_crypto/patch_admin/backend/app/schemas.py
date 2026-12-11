"""Pydantic v2 API schemas. Secret key bytes (key_hex) are NEVER serialized."""

from __future__ import annotations

import datetime as dt
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


# ---- Auth & Users ----

class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    role: str
    is_active: bool
    created_at: dt.datetime
    last_login_at: Optional[dt.datetime] = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=8, max_length=256)


class CreateUserRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")
    password: str = Field(min_length=8, max_length=256)
    role: Literal["admin", "operator", "viewer"] = "operator"


# ---- Keys ----

class KeyOut(BaseModel):
    key_id: int
    fingerprint_short: str
    fingerprint: str
    is_active: bool
    note: str
    created_at: dt.datetime
    asset_count: int = 0


class RotateKeyRequest(BaseModel):
    note: str = Field(default="", max_length=256)
    key_id: Optional[int] = Field(default=None, ge=1, le=65535)


class ReencryptReleaseRequest(BaseModel):
    target_key_id: Optional[int] = Field(default=None, ge=1, le=65535)
    mode: Literal["full", "head"] = "full"
    nonce_mode: Literal["deterministic", "random"] = "deterministic"


class ReencryptReleaseResult(BaseModel):
    version: str
    target_key_id: int
    reencrypted: int
    already_on_target: int
    total_assets: int


# ---- Releases & Channels ----

class ChannelOut(BaseModel):
    name: str
    description: str
    active_version: Optional[str] = None
    previous_version: Optional[str] = None
    active_file_count: int = 0
    active_enc_bytes: int = 0
    updated_by: str
    updated_at: dt.datetime


class ReleaseCreateRequest(BaseModel):
    version: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")
    min_client_version: str = Field(default="69.0.0", min_length=1, max_length=64)
    notes: str = Field(default="", max_length=4000)
    clone_from: Optional[str] = Field(default=None, max_length=64)


class ReleaseOut(BaseModel):
    id: int
    version: str
    status: str
    min_client_version: str
    notes: str
    parent_version: Optional[str] = None
    file_count: int
    total_plain_bytes: int
    total_enc_bytes: int
    created_by: str
    created_at: dt.datetime
    published_at: Optional[dt.datetime] = None
    active_channels: List[str] = []
    key_ids: List[int] = []


class PublishRequest(BaseModel):
    channel: str = Field(default="prod", min_length=1, max_length=32, pattern=r"^[a-z0-9_-]+$")
    notes: Optional[str] = Field(default=None, max_length=4000)


class RollbackRequest(BaseModel):
    target_version: Optional[str] = Field(default=None, max_length=64)


# ---- Assets ----

class AssetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    rel_path: str
    key_id: int
    flags: int
    mode_name: str
    plain_size: int
    plain_md5: str
    enc_size: int
    enc_md5: str
    nonce_hex: str
    blob_sha256: str
    updated_at: dt.datetime


class AssetListResponse(BaseModel):
    version: str
    total: int
    page: int
    page_size: int
    items: List[AssetOut]


class UploadBatchResponse(BaseModel):
    version: str
    uploaded: int
    skipped_already_encrypted_imported: int
    errors: List[str]
    items: List[AssetOut]


class ImportDirRequest(BaseModel):
    source_dir: str = Field(min_length=1, max_length=1024)
    prefix: str = Field(default="", max_length=256)
    mode: Literal["full", "head"] = "full"
    nonce_mode: Literal["deterministic", "random"] = "deterministic"
    key_id: Optional[int] = Field(default=None, ge=1, le=65535)
    include_obb: bool = False


class ImportDirResponse(BaseModel):
    version: str
    source_dir: str
    imported: int
    encrypted_new: int
    reused_pmac: int
    total_enc_bytes: int
    errors: List[str]


class InspectResult(BaseModel):
    filename: str
    kind: Literal["pmac_valid", "pmac_invalid", "legacy_cryptopp", "plain"]
    disk_size: int
    version: Optional[int] = None
    mode_name: Optional[str] = None
    key_id: Optional[int] = None
    plain_size: Optional[int] = None
    nonce_hex: Optional[str] = None
    detail: str = ""


class DiffItem(BaseModel):
    rel_path: str
    change: Literal["added", "modified", "removed"]
    old_enc_size: Optional[int] = None
    new_enc_size: Optional[int] = None
    old_enc_md5: Optional[str] = None
    new_enc_md5: Optional[str] = None
    new_key_id: Optional[int] = None


class ReleaseDiffResponse(BaseModel):
    from_version: str
    to_version: str
    added_count: int
    modified_count: int
    removed_count: int
    download_bytes: int
    items: List[DiffItem]


# ---- Dashboard & Audit ----

class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    actor: str
    action: str
    target: str
    detail: str
    ip_address: str
    created_at: dt.datetime


class AuditLogListResponse(BaseModel):
    total: int
    page: int
    page_size: int
    items: List[AuditLogOut]


class DashboardStats(BaseModel):
    crypto_backend: str
    database_dialect: str
    active_key_id: int
    total_keys: int
    total_releases: int
    published_releases: int
    draft_releases: int
    total_asset_refs: int
    logical_enc_bytes: int
    unique_blobs: int
    disk_blob_bytes: int
    dedup_saved_bytes: int
    channels: List[ChannelOut]
    extension_breakdown: Dict[str, int]
    recent_logs: List[AuditLogOut]


class GcResult(BaseModel):
    removed_blobs: int
    freed_bytes: int
    remaining_blobs: int
