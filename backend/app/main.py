"""FastAPI application entry point."""
from contextlib import asynccontextmanager
import asyncio
import mimetypes

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from sqlalchemy import select

from app.api.admin import router as admin_router
from app.api.analyst import router as analyst_router
from app.api.auth import router as auth_router
from app.api.onboarding import router as onboarding_router
from app.core.config import UPLOAD_DIR, settings
from app.core.limits import limiter
from app.core.logging import configure_logging, logger
from app.core.security import decrypt_config_secret, get_current_user
from app.db.database import AsyncSessionLocal, get_db, init_db
from app.db.models import MediaUpload, OnboardingCase, SystemConfig, User
from app.services.retention import purge_expired_biometrics


configure_logging()


async def _retention_worker():
    while True:
        try:
            async with AsyncSessionLocal() as db:
                await purge_expired_biometrics(db)
        except Exception as exc:
            logger.error("Biometric retention task failed: {}", exc)
        await asyncio.sleep(3600)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.app_env.lower() == "production" and (
        settings.jwt_secret == "hexaware-trustguard-local-development-secret"
        or len(settings.jwt_secret) < 32
    ):
        raise RuntimeError("Production startup requires a unique JWT_SECRET of at least 32 characters")
    await init_db()
    async with AsyncSessionLocal() as db:
        stored = (await db.execute(select(SystemConfig))).scalars().all()
        for item in stored:
            if item.key == "azure_openai_api_key":
                try:
                    settings.azure_openai_api_key = decrypt_config_secret(item.value)
                except RuntimeError as exc:
                    logger.warning("Azure API key could not be decrypted; configure it again in Admin: {}", exc)
            elif item.key == "teams_webhook_url":
                try:
                    settings.teams_webhook_url = decrypt_config_secret(item.value)
                except RuntimeError as exc:
                    logger.warning("Teams webhook could not be decrypted; configure it again in Admin: {}", exc)
            elif hasattr(settings, item.key):
                existing = getattr(settings, item.key)
                value = item.value
                if isinstance(existing, bool):
                    value = value.lower() in {"true", "1", "yes"}
                elif isinstance(existing, int):
                    value = int(value)
                elif isinstance(existing, float):
                    value = float(value)
                setattr(settings, item.key, value)
    retention_task = asyncio.create_task(_retention_worker())
    yield
    retention_task.cancel()
    try:
        await retention_task
    except asyncio.CancelledError:
        pass


app = FastAPI(title="Hexaware TrustGuard", version="1.0.0", lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


@app.get("/uploads/{relative_path:path}")
async def protected_upload(relative_path: str, current: User = Depends(get_current_user), db=Depends(get_db)):
    """Serve local evidence only to its candidate or authorized reviewers."""
    root = UPLOAD_DIR.resolve()
    file_path = (root / relative_path).resolve()
    if root not in file_path.parents or not file_path.is_file():
        raise HTTPException(404, "Media not found")
    relative = file_path.relative_to(root)
    allowed = relative.parts[0] in {
        "sample_id.png", "sample_selfie.png", "sample_id_genuine.png",
        "sample_id_tampered.png", "sample_selfie_genuine.png", "sample_replay_video.mp4",
        "ela_verified.png", "ela_proxy.png", "ela_forged.png", "ela_mule.png",
    }
    if relative.parts[0] == "candidates" and len(relative.parts) > 1:
        allowed = current.role in {"ANALYST", "ADMIN"} or relative.parts[1] == str(current.id)
    else:
        uploaded = await db.scalar(select(MediaUpload).where(MediaUpload.file_path == str(file_path)))
        if uploaded is not None and (
            current.role in {"ANALYST", "ADMIN"} or uploaded.user_id == current.id
        ):
            allowed = True
        cases = (await db.execute(select(OnboardingCase))).scalars().all()
        for case in cases:
            candidate_owned = case.candidate_id == current.id
            reviewer = current.role in {"ANALYST", "ADMIN"}
            case_dir = (root / case.external_ref).resolve()
            if case_dir in file_path.parents and (candidate_owned or reviewer):
                allowed = True
                break
            stored_paths = (case.id_image_path, case.photo_image_path, case.selfie_image_path, case.ela_heatmap_path)
            if str(file_path) in stored_paths and (candidate_owned or reviewer):
                allowed = True
                break
    if not allowed:
        raise HTTPException(403, "You are not authorized to view this media")
    media_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
    return FileResponse(file_path, media_type=media_type, headers={"Cache-Control": "private, no-store"})


app.include_router(auth_router)
app.include_router(onboarding_router)
app.include_router(analyst_router)
app.include_router(admin_router)


@app.get("/api/health")
async def health():
    return {"status": "healthy", "service": "Hexaware TrustGuard"}
