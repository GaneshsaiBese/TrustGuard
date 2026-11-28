"""Administration, configuration, demo reset and mock integration endpoints."""
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import encrypt_config_secret, require_roles
from app.db.database import get_db
from app.db.models import AuditLog, OnboardingCase, SystemConfig, User


router = APIRouter(prefix="/api", tags=["administration"])
admin_guard = require_roles("ADMIN")


@router.get("/users")
async def users(db: AsyncSession = Depends(get_db), current=Depends(admin_guard)):
    rows = (await db.execute(select(User).order_by(User.created_at))).scalars().all()
    return [{"id": u.id, "email": u.email, "name": u.full_name, "role": u.role, "is_active": u.is_active} for u in rows]


@router.get("/admin/audit-logs")
async def audit_logs(db: AsyncSession = Depends(get_db), current=Depends(admin_guard)):
    rows = (await db.execute(
        select(AuditLog, User.role)
        .outerjoin(User, User.email == AuditLog.actor)
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(100)
    )).all()
    return [{
        "timestamp": log.created_at.isoformat(),
        "actor_email": log.actor,
        "actor_role": log.actor_role or role or "SYSTEM",
        "action": log.action,
        "target_case_id": log.case_id,
        "details": log.details or {},
    } for log, role in rows]


class RoleRequest(BaseModel):
    role: str
    is_active: bool = True


@router.post("/users/{user_id}/role")
async def set_role(user_id: int, payload: RoleRequest, db: AsyncSession = Depends(get_db), current=Depends(admin_guard)):
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    if payload.role not in {"CANDIDATE", "ANALYST", "ADMIN"}:
        raise HTTPException(400, "Invalid role")
    user.role = payload.role
    user.is_active = payload.is_active
    db.add(AuditLog(actor=current.email, action="ROLE_CHANGED", details={"target": user.email, "role": payload.role}))
    await db.commit()
    return {"id": user.id, "email": user.email, "role": user.role, "is_active": user.is_active}


class ConfigRequest(BaseModel):
    approve_threshold: float | None = None
    review_threshold: float | None = None
    azure_openai_api_key: str | None = None
    azure_openai_endpoint: str | None = None
    azure_openai_deployment: str | None = None
    teams_webhook_url: str | None = None
    biometric_retention_days: int | None = None
    enforce_max_attempts: bool | None = None
    max_attempts: int | None = None


def _validate_https_url(value: str, label: str) -> None:
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise HTTPException(400, f"{label} must be a valid HTTPS URL")
    if parsed.hostname.lower() in {"localhost", "127.0.0.1", "::1"}:
        raise HTTPException(400, f"{label} cannot target localhost")


@router.get("/config")
async def get_config(db: AsyncSession = Depends(get_db), current=Depends(admin_guard)):
    return {
        "approve_threshold": settings.approve_threshold,
        "review_threshold": settings.review_threshold,
        "azure_openai_api_key": "" if not settings.azure_openai_api_key else "********",
        "azure_openai_endpoint": settings.azure_openai_endpoint,
        "azure_openai_deployment": settings.azure_openai_deployment,
        "teams_webhook_url": "" if not settings.teams_webhook_url else "********",
        "biometric_retention_days": settings.biometric_retention_days,
        "enforce_max_attempts": settings.enforce_max_attempts,
        "max_attempts": settings.max_attempts,
    }


@router.post("/config")
async def update_config(payload: ConfigRequest, db: AsyncSession = Depends(get_db), current=Depends(admin_guard)):
    updates = payload.model_dump(exclude_none=True)
    if "approve_threshold" in updates and not 0 <= updates["approve_threshold"] < settings.review_threshold:
        raise HTTPException(400, "Approve threshold must be non-negative and below the review threshold")
    if "review_threshold" in updates:
        if not 0 < updates["review_threshold"] <= 1:
            raise HTTPException(400, "Review threshold must be between 0 and 1")
        if updates["review_threshold"] <= updates.get("approve_threshold", settings.approve_threshold):
            raise HTTPException(400, "Review threshold must be higher than the approve threshold")
    if updates.get("biometric_retention_days", 1) < 1:
        raise HTTPException(400, "Biometric retention must be at least one day")
    if "max_attempts" in updates and updates["max_attempts"] < 1:
        raise HTTPException(400, "Maximum attempts must be at least one")
    for key in ("azure_openai_endpoint", "teams_webhook_url"):
        if updates.get(key):
            _validate_https_url(updates[key], key.replace("_", " ").title())
    if updates.get("azure_openai_api_key") in {"", "********"}:
        updates.pop("azure_openai_api_key", None)
    if updates.get("teams_webhook_url") == "********":
        updates.pop("teams_webhook_url", None)
    for key, value in updates.items():
        setattr(settings, key, value)
        stored_value = encrypt_config_secret(value) if key in {"azure_openai_api_key", "teams_webhook_url"} and value else str(value)
        existing = await db.scalar(select(SystemConfig).where(SystemConfig.key == key))
        if existing:
            existing.value = stored_value
        else:
            db.add(SystemConfig(key=key, value=stored_value))
    db.add(AuditLog(actor=current.email, action="CONFIG_UPDATED", details={"keys": list(updates.keys())}))
    await db.commit()
    return await get_config(db, current)


@router.post("/admin/reset-candidate-attempts")
async def reset_candidate_attempts(db: AsyncSession = Depends(get_db), current=Depends(admin_guard)):
    cases = (await db.execute(
        select(OnboardingCase).where(
            OnboardingCase.candidate_id.is_not(None),
            OnboardingCase.attempt_count > 0,
        )
    )).scalars().all()
    for case in cases:
        case.attempt_count = 0
    db.add(AuditLog(
        actor=current.email,
        action="CANDIDATE_ATTEMPTS_RESET",
        details={"cases_reset": len(cases)},
    ))
    await db.commit()
    return {"message": "Candidate attempt counts reset", "cases_reset": len(cases)}


class TeamsRequest(BaseModel):
    webhook_url: str


@router.post("/integrations/teams/test")
async def teams_test(payload: TeamsRequest, db: AsyncSession = Depends(get_db), current=Depends(admin_guard)):
    from app.services.notifier import dispatch_case_alert
    if payload.webhook_url:
        _validate_https_url(payload.webhook_url, "Teams webhook")
    result = await dispatch_case_alert({
        "external_ref": "TG-TEST",
        "candidate_name": "Integration Test",
        "risk_score": 0.42,
        "risk_label": "RECAPTURE_OR_REVIEW",
    }, payload.webhook_url)
    return result


@router.post("/integrations/azure/test")
async def azure_test(db: AsyncSession = Depends(get_db), current=Depends(admin_guard)):
    if not settings.azure_openai_api_key or not settings.azure_openai_endpoint:
        raise HTTPException(400, "Configure an Azure OpenAI endpoint and key first")
    try:
        from openai import AsyncOpenAI
        client = AsyncOpenAI(
            api_key=settings.azure_openai_api_key,
            base_url=f"{settings.azure_openai_endpoint.rstrip('/')}/openai/v1/",
        )
        response = await client.chat.completions.create(
            model=settings.azure_openai_deployment,
            messages=[{"role": "user", "content": "Return the word connected."}],
            max_tokens=8,
            timeout=10.0,
        )
        if not response.choices:
            raise RuntimeError("Azure OpenAI returned an empty response")
        return {"connected": True, "deployment": settings.azure_openai_deployment}
    except Exception as exc:
        logger.warning("Azure OpenAI connection test failed: {}", exc)
        raise HTTPException(502, "Azure OpenAI connection test failed; verify endpoint, deployment, key, and network access")


@router.post("/mock-receiver")
@router.post("/integrations/mock-receiver")
async def mock_receiver(payload: dict):
    return {"received": True, "event": payload}


@router.post("/reset-demo")
async def reset_demo(db: AsyncSession = Depends(get_db), current=Depends(admin_guard)):
    from app.seed_demo import seed_demo
    await seed_demo(reset=True)
    db.add(AuditLog(actor=current.email, action="DEMO_RESET", details={"scope": "all demo data"}))
    await db.commit()
    return {"message": "Demo data reset successfully"}
