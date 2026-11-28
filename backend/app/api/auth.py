"""Authentication and local password recovery endpoints."""
from datetime import datetime, timedelta, timezone
import secrets
import re
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.limits import limiter
from app.core.security import create_access_token, get_current_user, hash_password, require_roles, validate_password, verify_password
from app.db.database import get_db
from app.db.models import AuditLog, PasswordResetToken, User


router = APIRouter(prefix="/api", tags=["authentication"])
candidate_guard = require_roles("CANDIDATE")


@router.get("/me")
async def current_profile(current: User = Depends(get_current_user)):
    """Return server-authoritative role details for frontend route guards."""
    return {"id": current.id, "email": current.email, "name": current.full_name, "role": current.role}


class RegisterRequest(BaseModel):
    email: str
    full_name: str
    password: str


class LoginRequest(BaseModel):
    email: str
    password: str


class ForgotRequest(BaseModel):
    email: str


class ResetRequest(BaseModel):
    token: str
    new_password: str


@router.post("/register")
@limiter.limit("5/hour")
async def register(request: Request, payload: RegisterRequest, db: AsyncSession = Depends(get_db)):
    validate_password(payload.password)
    if not payload.full_name.strip():
        raise HTTPException(400, "Full name is required")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", payload.email.strip()):
        raise HTTPException(400, "A valid email address is required")
    existing = await db.scalar(select(User).where(User.email == payload.email.lower()))
    if existing:
        raise HTTPException(409, "Email already registered")
    user = User(email=payload.email.lower(), full_name=payload.full_name.strip(), password_hash=hash_password(payload.password), role="CANDIDATE")
    db.add(user)
    await db.commit()
    await db.refresh(user)
    db.add(AuditLog(actor=user.email, action="USER_REGISTERED", details={"role": "CANDIDATE"}))
    await db.commit()
    return {"id": user.id, "email": user.email, "role": user.role}


@router.post("/login")
@limiter.limit("5/minute")
async def login(request: Request, payload: LoginRequest, db: AsyncSession = Depends(get_db)):
    user = await db.scalar(select(User).where(User.email == payload.email.strip().lower()))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(401, "Invalid email or password")
    user.last_login_at = datetime.now(timezone.utc)
    db.add(AuditLog(actor=user.email, action="LOGIN_SUCCESS", details={}))
    await db.commit()
    token = create_access_token(str(user.id), user.role, user.token_version)
    return {"access_token": token, "token_type": "bearer", "user": {"id": user.id, "email": user.email, "name": user.full_name, "role": user.role}}


@router.post("/forgot-password")
@limiter.limit("3/hour")
async def forgot_password(request: Request, payload: ForgotRequest, db: AsyncSession = Depends(get_db)):
    user = await db.scalar(select(User).where(User.email == payload.email.strip().lower()))
    if user is None:
        return {"message": "If the account exists, a reset token has been generated.", "reset_token": None}
    token = secrets.token_urlsafe(32)
    reset = PasswordResetToken(user_id=user.id, token=token, expires_at=datetime.now(timezone.utc) + timedelta(hours=2))
    db.add(reset)
    db.add(AuditLog(actor=user.email, action="PASSWORD_RESET_REQUESTED", details={"delivery": "local-display"}))
    await db.commit()
    return {"message": "Reset token generated for local demo use.", "reset_token": token}


@router.post("/reset-password")
async def reset_password(payload: ResetRequest, db: AsyncSession = Depends(get_db)):
    validate_password(payload.new_password)
    reset = await db.scalar(select(PasswordResetToken).where(PasswordResetToken.token == payload.token, PasswordResetToken.used.is_(False)))
    if reset is None:
        raise HTTPException(400, "Invalid reset token")
    expires = reset.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires < datetime.now(timezone.utc):
        raise HTTPException(400, "Reset token has expired")
    user = await db.get(User, reset.user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    user.password_hash = hash_password(payload.new_password)
    user.token_version += 1
    reset.used = True
    db.add(AuditLog(actor=user.email, action="PASSWORD_RESET_COMPLETED", details={}))
    await db.commit()
    return {"message": "Password updated successfully"}


class ProfileUpdateRequest(BaseModel):
    notification_email: str | None = None
    email_alerts: bool | None = None
    status_alerts: bool | None = None


@router.get("/profile")
async def get_profile(current: User = Depends(candidate_guard)):
    return {
        "id": current.id,
        "email": current.email,
        "notification_email": current.notification_email or current.email,
        "email_alerts": current.email_alerts,
        "status_alerts": current.status_alerts,
        "last_login_at": current.last_login_at.isoformat() if current.last_login_at else None,
        "biometric_consent_at": current.biometric_consent_at.isoformat() if current.biometric_consent_at else None,
        "biometric_consent_policy": current.biometric_consent_policy,
        "raw_biometrics_purged_at": current.raw_biometrics_purged_at.isoformat() if current.raw_biometrics_purged_at else None,
    }


@router.patch("/profile")
async def update_profile(
    payload: ProfileUpdateRequest,
    current: User = Depends(candidate_guard),
    db: AsyncSession = Depends(get_db),
):
    if payload.notification_email is not None:
        address = payload.notification_email.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", address):
            raise HTTPException(400, "A valid notification email address is required")
        current.notification_email = address
    if payload.email_alerts is not None:
        current.email_alerts = payload.email_alerts
    if payload.status_alerts is not None:
        current.status_alerts = payload.status_alerts
    db.add(AuditLog(actor=current.email, action="PROFILE_SETTINGS_UPDATED", details={}))
    await db.commit()
    return await get_profile(current)


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


@router.post("/change-password")
async def change_password(
    payload: ChangePasswordRequest,
    current: User = Depends(candidate_guard),
    db: AsyncSession = Depends(get_db),
):
    if not verify_password(payload.current_password, current.password_hash):
        raise HTTPException(400, "Current password is incorrect")
    validate_password(payload.new_password)
    current.password_hash = hash_password(payload.new_password)
    current.token_version += 1
    db.add(AuditLog(actor=current.email, action="PASSWORD_CHANGED", details={"sessions_revoked": True}))
    await db.commit()
    return {"message": "Password changed. Sign in again with your new password."}
