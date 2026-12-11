"""Authentication (scrypt + HS256 JWT), RBAC dependencies, and strict path validation."""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import json
import re
import secrets
from pathlib import PurePosixPath
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import settings
from .database import get_db
from .models import AdminUser, AuditLog, PlayerAccount, utcnow

_bearer = HTTPBearer(auto_error=False)
_VERSION_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_CHANNEL_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
_ROLE_RANK = {"viewer": 1, "operator": 2, "admin": 3}


def hash_password(password: str) -> str:
    """Hash a password with stdlib scrypt (random 16-byte salt)."""
    salt = secrets.token_bytes(16)
    n, r, p = 16384, 8, 1
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n_s, r_s, p_s, salt_hex, dk_hex = stored.split("$")
        if scheme != "scrypt":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_s),
            r=int(r_s),
            p=int(p_s),
            dklen=len(expected),
        )
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(txt: str) -> bytes:
    pad = "=" * (-len(txt) % 4)
    return base64.urlsafe_b64decode(txt + pad)


def create_access_token(user: AdminUser) -> tuple[str, int]:
    now = int(dt.datetime.now(dt.timezone.utc).timestamp())
    ttl = settings.jwt_expire_minutes * 60
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "aud": "admin",
        "sub": user.username,
        "uid": user.id,
        "role": user.role,
        "iat": now,
        "exp": now + ttl,
    }
    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = hmac.new(settings.jwt_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{_b64url_encode(sig)}", ttl


def decode_access_token(token: str) -> dict:
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Malformed JWT")
    h_b64, p_b64, s_b64 = parts
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    expected_sig = hmac.new(settings.jwt_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    actual_sig = _b64url_decode(s_b64)
    if not hmac.compare_digest(expected_sig, actual_sig):
        raise ValueError("Invalid JWT signature")
    header = json.loads(_b64url_decode(h_b64))
    if header.get("alg") != "HS256":
        raise ValueError("Unsupported JWT alg")
    payload = json.loads(_b64url_decode(p_b64))
    now = int(dt.datetime.now(dt.timezone.utc).timestamp())
    if int(payload.get("exp", 0)) < now:
        raise ValueError("JWT expired")
    return payload


def get_current_user(
    creds: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
    db: Session = Depends(get_db),
) -> AdminUser:
    if creds is None or creds.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = decode_access_token(creds.credentials)
        # Reject player tokens from ever accessing admin endpoints
        if payload.get("aud", "admin") != "admin":
            raise ValueError("Invalid token audience")
        uid = int(payload["uid"])
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user = db.get(AdminUser, uid)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account disabled")
    return user


def _require_role(min_role: str):
    min_rank = _ROLE_RANK[min_role]

    def _dep(user: AdminUser = Depends(get_current_user)) -> AdminUser:
        if _ROLE_RANK.get(user.role, 0) < min_rank:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires role '{min_role}' or higher (current: '{user.role}')",
            )
        return user

    return _dep


require_viewer = _require_role("viewer")
require_operator = _require_role("operator")
require_admin = _require_role("admin")


def create_player_token(player: PlayerAccount) -> tuple[str, int]:
    """Issue a separate audience ('player') JWT that cannot call admin APIs."""
    now = int(dt.datetime.now(dt.timezone.utc).timestamp())
    ttl = settings.jwt_expire_minutes * 60
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "aud": "player",
        "sub": player.username,
        "pid": player.id,
        "puid": player.uid,
        "srv": player.server_code,
        "iat": now,
        "exp": now + ttl,
    }
    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = hmac.new(settings.jwt_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{_b64url_encode(sig)}", ttl


def get_current_player(
    creds: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
    db: Session = Depends(get_db),
) -> PlayerAccount:
    if creds is None or creds.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Player authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = decode_access_token(creds.credentials)
        if payload.get("aud") != "player":
            raise ValueError("Not a player token")
        pid = int(payload["pid"])
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired player token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    player = db.get(PlayerAccount, pid)
    if player is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Player not found")
    if player.status == "banned":
        now = utcnow()
        until = player.banned_until
        if until is not None and until.tzinfo is None:
            until = until.replace(tzinfo=dt.timezone.utc)
        if until is not None and now >= until:
            player.status = "active"
            player.ban_reason = ""
            player.banned_until = None
            db.commit()
        else:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Account banned: {player.ban_reason or 'Violation'}",
            )
    return player


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "local")[:64]


def write_audit(
    db: Session,
    *,
    actor: str,
    action: str,
    target: str = "",
    detail: str = "",
    ip_address: str = "",
) -> None:
    db.add(
        AuditLog(
            actor=actor,
            action=action,
            target=target[:128],
            detail=detail,
            ip_address=ip_address[:64],
        )
    )


def validate_version(version: str) -> str:
    v = version.strip()
    if not _VERSION_RE.match(v) or v in (".", ".."):
        raise HTTPException(status_code=400, detail=f"Invalid version identifier: {version!r}")
    return v


def validate_channel(channel: str) -> str:
    c = channel.strip().lower()
    if not _CHANNEL_RE.match(c):
        raise HTTPException(status_code=400, detail=f"Invalid channel name: {channel!r}")
    return c


def sanitize_rel_path(raw: str) -> str:
    """Normalize an asset relative path and reject traversal / absolute / control characters."""
    if not raw or "\x00" in raw:
        raise ValueError("Empty or null-containing path")
    if any(ord(ch) < 32 for ch in raw):
        raise ValueError(f"Control character in path: {raw!r}")
    norm = raw.replace("\\", "/").strip()
    while norm.startswith("./"):
        norm = norm[2:]
    norm = norm.lstrip("/")
    if not norm or len(norm) > 512:
        raise ValueError(f"Invalid path length: {raw!r}")
    if ":" in norm.split("/")[0]:
        raise ValueError(f"Drive prefix not allowed in path: {raw!r}")
    parts = [p for p in norm.split("/") if p != ""]
    if not parts or any(p in (".", "..") for p in parts):
        raise ValueError(f"Path traversal blocked: {raw!r}")
    cleaned = PurePosixPath(*parts).as_posix()
    return cleaned
