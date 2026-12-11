"""Authentication & Admin RBAC user management endpoints."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import AdminUser, utcnow
from ..schemas import (
    ChangePasswordRequest,
    CreateUserRequest,
    LoginRequest,
    TokenResponse,
    UserOut,
)
from ..security import (
    client_ip,
    create_access_token,
    get_current_user,
    hash_password,
    require_admin,
    verify_password,
    write_audit,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, request: Request, db: Session = Depends(get_db)) -> TokenResponse:
    user = db.scalar(select(AdminUser).where(AdminUser.username == body.username.strip()))
    if user is None or not user.is_active or not verify_password(body.password, user.password_hash):
        write_audit(
            db,
            actor=body.username.strip()[:64] or "anonymous",
            action="auth.login_failed",
            ip_address=client_ip(request),
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )

    user.last_login_at = utcnow()
    token, ttl = create_access_token(user)
    write_audit(
        db,
        actor=user.username,
        action="auth.login",
        target=f"role={user.role}",
        ip_address=client_ip(request),
    )
    db.commit()
    db.refresh(user)
    return TokenResponse(access_token=token, expires_in=ttl, user=UserOut.model_validate(user))


@router.get("/me", response_model=UserOut)
def me(user: AdminUser = Depends(get_current_user)) -> UserOut:
    return UserOut.model_validate(user)


@router.post("/change-password", status_code=204)
def change_password(
    body: ChangePasswordRequest,
    request: Request,
    user: AdminUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    user.password_hash = hash_password(body.new_password)
    write_audit(
        db,
        actor=user.username,
        action="auth.change_password",
        target=user.username,
        ip_address=client_ip(request),
    )
    db.commit()


@router.get("/users", response_model=List[UserOut])
def list_users(
    _admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> List[UserOut]:
    rows = db.scalars(select(AdminUser).order_by(AdminUser.id)).all()
    return [UserOut.model_validate(u) for u in rows]


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(
    body: CreateUserRequest,
    request: Request,
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> UserOut:
    existing = db.scalar(select(AdminUser).where(AdminUser.username == body.username))
    if existing is not None:
        raise HTTPException(status_code=409, detail=f"Username '{body.username}' already exists")
    u = AdminUser(
        username=body.username,
        password_hash=hash_password(body.password),
        role=body.role,
        is_active=True,
    )
    db.add(u)
    write_audit(
        db,
        actor=admin.username,
        action="auth.user_create",
        target=body.username,
        detail=f"role={body.role}",
        ip_address=client_ip(request),
    )
    db.commit()
    db.refresh(u)
    return UserOut.model_validate(u)
