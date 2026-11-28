"""Scheduled local biometric-media retention enforcement."""
from datetime import datetime, timedelta, timezone
import hashlib
from pathlib import Path

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import UPLOAD_DIR, settings
from app.db.models import AuditLog, MediaUpload, OnboardingCase


async def purge_expired_biometrics(db: AsyncSession) -> int:
    """Delete evidence older than the configured TTL and retain only integrity digests."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=settings.biometric_retention_days)
    root = UPLOAD_DIR.resolve()
    cases = (await db.execute(select(OnboardingCase))).scalars().all()
    purged = 0
    for case in cases:
        created_at = case.created_at
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        if created_at >= cutoff or case.raw_biometrics_purged_at:
            continue
        digest = hashlib.sha256()
        removed = 0
        evidence = case.evidence or {}
        liveness = evidence.get("liveness", {})
        paths = (case.id_image_path, case.photo_image_path, case.selfie_image_path, case.ela_heatmap_path, liveness.get("representative_frame_path"))
        for value in paths:
            if not value:
                continue
            path = Path(value).resolve()
            if root not in path.parents or path.name.startswith("sample_") or not path.is_file():
                continue
            digest.update(path.read_bytes())
            path.unlink()
            removed += 1
        case.id_image_path = None
        case.photo_image_path = None
        case.selfie_image_path = None
        case.ela_heatmap_path = None
        case.face_hash = None
        case.raw_biometrics_purged_at = datetime.now(timezone.utc)
        case.evidence = {"biometrics_purged": True, "audit_sha256": digest.hexdigest()}
        db.add(AuditLog(
            case_id=case.id,
            actor="system:retention",
            action="RAW_BIOMETRICS_TTL_PURGED",
            details={"sha256": digest.hexdigest(), "files_removed": removed, "purged_at": case.raw_biometrics_purged_at.isoformat()},
        ))
        purged += 1
    old_uploads = (await db.execute(
        select(MediaUpload).where(MediaUpload.created_at < cutoff)
    )).scalars().all()
    for upload in old_uploads:
        path = Path(upload.file_path).resolve()
        digest = hashlib.sha256()
        if root in path.parents and path.is_file():
            digest.update(path.read_bytes())
            path.unlink()
        await db.delete(upload)
        db.add(AuditLog(
            actor="system:retention",
            action="ORPHAN_BIOMETRICS_TTL_PURGED",
            details={
                "candidate_id": upload.user_id,
                "media_kind": upload.kind,
                "sha256": digest.hexdigest(),
                "purged_at": datetime.now(timezone.utc).isoformat(),
            },
        ))
        purged += 1
    if purged:
        await db.commit()
        logger.info("Biometric retention purged {} expired case(s)", purged)
    return purged
