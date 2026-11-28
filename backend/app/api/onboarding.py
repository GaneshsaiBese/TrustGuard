"""Candidate media uploads, onboarding submissions and status APIs."""
from datetime import date, datetime, timezone
import hashlib
import random
from pathlib import Path
from uuid import uuid4

import cv2
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import UPLOAD_DIR, settings
from app.core.limits import limiter
from app.core.security import get_current_user, require_roles
from app.db.database import get_db
from app.db.models import AuditLog, HROfferRecord, MediaUpload, Notification, OnboardingCase, User
from app.services.agent import run_trustguard_agent
from app.services.notifier import dispatch_case_alert


router = APIRouter(prefix="/api", tags=["onboarding"])
candidate_guard = require_roles("CANDIDATE")
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MIN_UPLOAD_BYTES = 1024
CONSENT_POLICY = "DPDP-2026.1"
class SubmitRequest(BaseModel):
    onboarding_type: str = "EMPLOYEE"
    full_name: str = ""
    email: str = ""
    dob: str = ""
    employee_id: str = ""
    nationality: str = ""
    sample_preset: str | None = None
    challenge_type: str = "TURN_LEFT"
    virtual_cam_flag: bool = False
    device_hash: str | None = None
    ip_address: str | None = None
    doc_id: str | None = None
    photo_image_path: str | None = None
    id_image_path: str | None = None
    selfie_image_path: str | None = None
    biometric_consent: bool = False
    offer_id: str | None = None


@router.get("/challenge")
async def challenge():
    return {"challenge": random.choice(["TURN_LEFT", "TURN_RIGHT", "BLINK", "SMILE"])}


@router.get("/hr-offer")
async def hr_offer(current: User = Depends(candidate_guard), db: AsyncSession = Depends(get_db)):
    offer = await db.scalar(select(HROfferRecord).where(HROfferRecord.candidate_email == current.email))
    if offer is None:
        return {"found": False}
    return {
        "found": True,
        "offer_id": offer.offer_id,
        "expected_name": offer.expected_name,
        "expected_dob": offer.expected_dob,
        "department": offer.department,
        "role_title": offer.role_title,
        "joining_date": offer.joining_date,
    }


async def _save_upload(upload: UploadFile, kind: str, user: User, db: AsyncSession) -> dict:
    suffix = Path(upload.filename or "").suffix.lower()
    allowed = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".mp4": "video/mp4",
        ".webm": "video/webm",
    }
    image_suffixes = {".png", ".jpg", ".jpeg"}
    if suffix not in allowed:
        raise HTTPException(400, f"Unsupported {kind} file type")
    if kind in {"id_document", "candidate_photo"} and suffix not in image_suffixes:
        raise HTTPException(400, f"{kind.replace('_', ' ').capitalize()} must be a PNG or JPEG image")
    if kind == "selfie_media" and suffix not in {".mp4", ".webm"}:
        raise HTTPException(400, "Video verification must be an MP4 or WebM video")
    content = await upload.read(MAX_UPLOAD_BYTES + 1)
    await upload.close()
    if len(content) < MIN_UPLOAD_BYTES or len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(400, f"{kind.capitalize()} upload must be at least 1 KB and no larger than 15 MB")
    signature_ok = (
        (suffix in {".jpg", ".jpeg"} and content.startswith(b"\xff\xd8\xff"))
        or (suffix == ".png" and content.startswith(b"\x89PNG\r\n\x1a\n"))
        or (suffix == ".mp4" and b"ftyp" in content[:32])
        or (suffix == ".webm" and content.startswith(b"\x1a\x45\xdf\xa3"))
    )
    expected_mime = allowed[suffix]
    supplied_mime = (upload.content_type or "").lower().split(";", 1)[0].strip()
    if not signature_ok or (supplied_mime and supplied_mime not in {expected_mime, "application/octet-stream"}):
        raise HTTPException(400, "The uploaded file content does not match its declared media type")
    user_dir = UPLOAD_DIR / uuid4().hex
    user_dir.mkdir(parents=True, exist_ok=False)
    stored = user_dir / f"{kind}{suffix}"
    stored.write_bytes(content)
    db.add(MediaUpload(
        user_id=user.id,
        file_path=str(stored.resolve()),
        kind=kind,
    ))
    await db.commit()
    return {"path": str(stored), "filename": upload.filename, "size": len(content)}


async def _ensure_candidate_unlocked(user: User, db: AsyncSession) -> None:
    latest_attempt = await db.scalar(select(func.max(OnboardingCase.attempt_count)).where(
        OnboardingCase.candidate_id == user.id
    )) or 0
    approved_case = await db.scalar(select(OnboardingCase.id).where(
        OnboardingCase.candidate_id == user.id,
        OnboardingCase.status == "APPROVED",
    ).limit(1))
    if approved_case is not None:
        raise HTTPException(400, "This case has already been approved and cannot be resubmitted.")
    if settings.enforce_max_attempts and latest_attempt >= settings.max_attempts:
        raise HTTPException(
            403,
            f"Maximum {settings.max_attempts} verification attempts reached. Your case is locked for HR/Compliance manual review.",
        )


@router.post("/upload/id-document")
async def upload_id_document(
    file: UploadFile = File(...),
    current: User = Depends(candidate_guard),
    db: AsyncSession = Depends(get_db),
):
    """Persist an uploaded ID image under the local upload directory."""
    await _ensure_candidate_unlocked(current, db)
    return await _save_upload(file, "id_document", current, db)


@router.post("/upload/selfie-media")
async def upload_selfie_media(
    file: UploadFile = File(...),
    current: User = Depends(candidate_guard),
    db: AsyncSession = Depends(get_db),
):
    """Persist the required MP4/WebM video-KYC clip for local forensic analysis."""
    await _ensure_candidate_unlocked(current, db)
    return await _save_upload(file, "selfie_media", current, db)


@router.post("/upload/candidate-photo")
async def upload_candidate_photo(
    file: UploadFile = File(...),
    current: User = Depends(candidate_guard),
    db: AsyncSession = Depends(get_db),
):
    """Persist an optional candidate portrait separately from required video evidence."""
    await _ensure_candidate_unlocked(current, db)
    return await _save_upload(file, "candidate_photo", current, db)


async def _validated_uploaded_path(
    value: str | None,
    allowed_suffixes: set[str],
    label: str,
    kind: str,
    user: User,
    db: AsyncSession,
) -> Path:
    if not value:
        raise HTTPException(400, f"{label} is required")
    path = Path(value).resolve()
    upload_root = UPLOAD_DIR.resolve()
    if path != upload_root and upload_root not in path.parents:
        raise HTTPException(400, f"{label} path is invalid")
    if path.suffix.lower() not in allowed_suffixes or not path.is_file():
        raise HTTPException(400, f"{label} file is missing or has an unsupported format")
    media = await db.scalar(select(MediaUpload).where(
        MediaUpload.user_id == user.id,
        MediaUpload.file_path == str(path),
        MediaUpload.kind == kind,
    ))
    if media is None:
        raise HTTPException(400, f"{label} must be uploaded by the signed-in candidate")
    if path.stat().st_size < MIN_UPLOAD_BYTES:
        raise HTTPException(400, f"{label} must contain at least 1 KB of media")
    return path


@router.post("/submit")
@limiter.limit("30/minute")
async def submit(
    payload: SubmitRequest,
    request: Request,
    current: User = Depends(candidate_guard),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_candidate_unlocked(current, db)
    latest_attempt = await db.scalar(select(func.max(OnboardingCase.attempt_count)).where(
        OnboardingCase.candidate_id == current.id
    )) or 0
    attempt_count = latest_attempt + 1
    soft_limit_exceeded = (
        not settings.enforce_max_attempts
        and attempt_count >= settings.max_attempts
    )
    if not payload.biometric_consent:
        raise HTTPException(400, f"Explicit biometric consent for {CONSENT_POLICY} is required")
    if payload.email.strip().lower() != current.email.lower():
        raise HTTPException(400, "The applicant email must match the signed-in candidate account")
    if payload.sample_preset is not None:
        raise HTTPException(400, "Demo presets are available only in the analyst simulation sandbox")
    if not payload.full_name.strip() or not payload.dob.strip():
        raise HTTPException(400, "Full name and date of birth are required")
    try:
        birth_date = date.fromisoformat(payload.dob)
    except ValueError as exc:
        raise HTTPException(400, "Date of birth must be a valid ISO date.") from exc
    if birth_date >= date.today():
        raise HTTPException(400, "Date of birth cannot be today or in the future.")
    photo_path = None
    if payload.photo_image_path:
        photo_path = await _validated_uploaded_path(
            payload.photo_image_path,
            {".png", ".jpg", ".jpeg"},
            "Optional photograph",
            "candidate_photo",
            current,
            db,
        )
        if cv2.imread(str(photo_path)) is None:
            raise HTTPException(400, "Optional photograph must be a readable PNG or JPEG image")
    id_path = await _validated_uploaded_path(
        payload.id_image_path, {".png", ".jpg", ".jpeg"}, "ID document image", "id_document", current, db
    )
    selfie_path = await _validated_uploaded_path(
        payload.selfie_image_path,
        {".mp4", ".webm"},
        "Required video verification",
        "selfie_media",
        current,
        db,
    )
    id_image = cv2.imread(str(id_path))
    if id_image is None:
        raise HTTPException(400, "ID document must be a readable PNG or JPEG image")
    is_video = selfie_path.suffix.lower() in {".mp4", ".webm"}
    capture = cv2.VideoCapture(str(selfie_path))
    opened = capture.isOpened()
    capture.release()
    if not opened:
        raise HTTPException(400, "Video verification file could not be opened")

    offer = await db.scalar(select(HROfferRecord).where(HROfferRecord.candidate_email == current.email))
    if payload.offer_id and (offer is None or payload.offer_id != offer.offer_id):
        raise HTTPException(400, "Offer ID does not match the HR record")

    ref = f"TG-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{random.randint(100000, 999999)}"
    case_dir = UPLOAD_DIR / ref
    case_dir.mkdir(parents=True, exist_ok=True)
    form_data = {
        "full_name": payload.full_name,
        "dob": payload.dob,
        "employee_id": payload.employee_id,
        "nationality": payload.nationality,
        "offer_id": offer.offer_id if offer else payload.offer_id,
        "department": offer.department if offer else "",
        "role_title": offer.role_title if offer else "",
        "joining_date": offer.joining_date if offer else "",
    }
    ip_address = payload.ip_address or (request.client.host if request.client else "127.0.0.1")
    device_hash = payload.device_hash or hashlib.sha256(ip_address.encode()).hexdigest()[:24]
    case = OnboardingCase(
        external_ref=ref,
        candidate_id=current.id,
        attempt_count=attempt_count,
        candidate_name=payload.full_name,
        email=payload.email,
        onboarding_type=payload.onboarding_type,
        form_data=form_data,
        status="SUBMITTED",
        id_image_path=str(id_path),
        photo_image_path=str(photo_path) if photo_path else None,
        selfie_image_path=str(selfie_path),
        device_hash=device_hash,
        ip_address=ip_address,
        doc_id=payload.doc_id,
        offer_id=offer.offer_id if offer else payload.offer_id,
        virtual_cam_flag=payload.virtual_cam_flag,
        risk_score=0.0,
        risk_label="PENDING",
    )
    db.add(case)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "Another submission used this attempt number. Refresh your status before trying again.") from exc
    rows = (await db.execute(select(OnboardingCase))).scalars().all()
    all_cases = [{
        "external_ref": row.external_ref,
        "candidate_id": row.candidate_id,
        "email": row.email,
        "candidate_name": row.candidate_name,
        "status": row.status,
        "risk_score": row.risk_score,
        "device_hash": row.device_hash,
        "ip_address": row.ip_address,
        "doc_id": row.doc_id,
        "face_hash": row.face_hash,
        "created_at": row.created_at.isoformat(),
    } for row in rows]
    now = datetime.now(timezone.utc)
    current.biometric_consent_at = now
    current.biometric_consent_policy = CONSENT_POLICY
    state = await run_trustguard_agent({
        "case_id": case.id,
        "external_ref": ref,
        "candidate_name": payload.full_name,
        "form_data": form_data,
        "id_image_path": str(id_path),
        "photo_image_path": str(photo_path) if photo_path else None,
        "selfie_image_path": str(selfie_path),
        "session_dir": str(case_dir),
        "challenge_type": payload.challenge_type,
        "virtual_cam_flag": payload.virtual_cam_flag,
        "is_video": is_video,
        "all_cases": all_cases,
        "hr_offer": {
            "offer_id": offer.offer_id,
            "expected_name": offer.expected_name,
            "expected_dob": offer.expected_dob,
            "department": offer.department,
            "role_title": offer.role_title,
            "joining_date": offer.joining_date,
        } if offer else None,
    })
    case.risk_score = state["risk_score"]
    case.risk_label = state["risk_label"]
    case.evidence = {
        **state["evidence"],
        "hr_offer": state.get("hr_offer_evidence", {}),
        "risk_signals": state.get("weighted_components", {}),
        "graph": state.get("graph", {}),
    }
    case.audit_report = state["audit_report"]
    case.face_hash = state.get("face_hash")
    case.ela_heatmap_path = state["evidence"]["document"].get("ela_heatmap_path")
    case.status = "HOLD" if state["risk_label"] == "HIGH_RISK_HOLD" else "REVIEW"
    case.updated_at = datetime.now(timezone.utc)
    db.add(AuditLog(case_id=case.id, actor=current.email, action="CASE_SUBMITTED", details={"risk": state["risk_score"], "label": state["risk_label"]}))
    if soft_limit_exceeded:
        db.add(AuditLog(
            case_id=case.id,
            actor=current.email,
            action="SOFT_LIMIT_EXCEEDED",
            details={
                "message": "SOFT_LIMIT_EXCEEDED: Candidate exceeded standard 5 attempts",
                "attempt_count": case.attempt_count,
                "max_attempts": settings.max_attempts,
            },
        ))
    db.add(AuditLog(
        case_id=case.id,
        actor=current.email,
        action="BIOMETRIC_CONSENT_RECORDED",
        details={"policy_version": CONSENT_POLICY, "consented_at": now.isoformat()},
    ))
    await db.commit()
    await db.refresh(case)
    if case.risk_label != "APPROVE_PROVISIONING":
        await dispatch_case_alert({
            "external_ref": case.external_ref,
            "candidate_name": case.candidate_name,
            "risk_score": case.risk_score,
            "risk_label": case.risk_label,
            "hr_offer_evidence": state.get("hr_offer_evidence", {}),
        })
    return _candidate_case_summary(case, soft_limit_exceeded=soft_limit_exceeded)


def _candidate_remarks(case: OnboardingCase) -> str:
    if case.status == "APPROVED" or case.decision in {"APPROVE", "APPROVED"}:
        return "An HR/Compliance analyst approved your identity verification."
    if case.status == "REJECTED" or case.decision in {"REJECT", "REJECTED"}:
        return "An HR/Compliance analyst reviewed your submission and did not approve it."
    if case.decision in {"RECAPTURE", "REQUEST_REUPLOAD"} or case.status == "RECAPTURE_REQUESTED":
        return case.analyst_notes or (case.evidence or {}).get("analyst_notes") or "An analyst requested a new upload. Please provide clear, complete ID and selfie/video media."
    if case.risk_label == "RECAPTURE_QUALITY":
        quality = (case.evidence or {}).get("liveness", {}).get("quality", {})
        return quality.get("guidance") or "Image quality needs improvement. Provide sharp media with even lighting and minimal glare."
    if case.risk_label == "HIGH_RISK_HOLD":
        return "Your submission has identity signals that require HR/Compliance review. No final decision has been made."
    return "Your identity submission is awaiting HR/Analyst review. No final decision has been made."


def _candidate_case_summary(
    case: OnboardingCase,
    soft_limit_exceeded: bool | None = None,
) -> dict:
    """Return only the candidate's own status; keep forensic evidence reviewer-only."""
    soft_limit = (
        not settings.enforce_max_attempts and case.attempt_count >= settings.max_attempts
        if soft_limit_exceeded is None
        else soft_limit_exceeded
    )
    return {
        "id": case.id,
        "external_ref": case.external_ref,
        "status": case.status,
        "decision": case.decision,
        "risk_score": case.risk_score,
        "attempt_count": case.attempt_count,
        "max_attempts": settings.max_attempts,
        "enforce_max_attempts": settings.enforce_max_attempts,
        "soft_limit_exceeded": soft_limit,
        "remarks": _candidate_remarks(case),
        "created_at": case.created_at.isoformat(),
    }


@router.post("/biometrics/purge")
async def purge_biometrics(current: User = Depends(candidate_guard), db: AsyncSession = Depends(get_db)):
    """Delete candidate media and derived images while retaining a content digest in audit history."""
    rows = (await db.execute(
        select(OnboardingCase).where(
            OnboardingCase.candidate_id == current.id,
        )
    )).scalars().all()
    root = UPLOAD_DIR.resolve()
    digest = hashlib.sha256()
    removed = 0
    now = datetime.now(timezone.utc)
    for case in rows:
        paths = [case.id_image_path, case.photo_image_path, case.selfie_image_path, case.ela_heatmap_path]
        evidence = case.evidence or {}
        liveness = evidence.get("liveness", {})
        paths.append(liveness.get("representative_frame_path"))
        for value in paths:
            if not value:
                continue
            path = Path(value).resolve()
            if root not in path.parents or path.name.startswith("sample_") or not path.is_file():
                continue
            content = path.read_bytes()
            digest.update(content)
            path.unlink()
            removed += 1
        case.id_image_path = None
        case.photo_image_path = None
        case.selfie_image_path = None
        case.ela_heatmap_path = None
        case.raw_biometrics_purged_at = now
        case.face_hash = None
        case.evidence = {"biometrics_purged": True, "audit_sha256": digest.hexdigest()}
    uploads = (await db.execute(select(MediaUpload).where(MediaUpload.user_id == current.id))).scalars().all()
    for upload in uploads:
        path = Path(upload.file_path).resolve()
        if root in path.parents and path.is_file():
            digest.update(path.read_bytes())
            path.unlink()
            removed += 1
        await db.delete(upload)
    biometrics_hash = digest.hexdigest()
    current.raw_biometrics_purged_at = now
    db.add(AuditLog(
        actor=current.email,
        action="RAW_BIOMETRICS_PURGED",
        details={"sha256": biometrics_hash, "files_removed": removed, "purged_at": now.isoformat()},
    ))
    await db.commit()
    return {"message": "Raw biometric files purged", "files_removed": removed, "audit_sha256": biometrics_hash}


@router.get("/my-status")
async def my_status(current: User = Depends(candidate_guard), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(
        select(OnboardingCase)
        .where(OnboardingCase.candidate_id == current.id)
        .order_by(OnboardingCase.attempt_count.desc(), OnboardingCase.created_at.desc())
    )).scalars().all()
    latest = rows[0] if rows else None
    used = latest.attempt_count if latest else 0
    approved = any(row.status == "APPROVED" for row in rows)
    locked = (settings.enforce_max_attempts and used >= settings.max_attempts) or approved
    return {
        "cases": [_candidate_case_summary(row) for row in rows],
        "latest": _candidate_case_summary(latest) if latest else None,
        "attempt_count": used,
        "max_attempts": settings.max_attempts,
        "remaining_attempts": max(0, settings.max_attempts - used),
        "enforce_max_attempts": settings.enforce_max_attempts,
        "soft_limit_exceeded": not settings.enforce_max_attempts and used >= settings.max_attempts,
        "locked": locked,
        "approved": approved,
    }


@router.get("/notifications")
async def notifications(current: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(
        select(Notification)
        .where(Notification.user_id == current.id)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(25)
    )).scalars().all()
    unread_count = await db.scalar(
        select(func.count(Notification.id)).where(
            Notification.user_id == current.id,
            Notification.is_read.is_(False),
        )
    )
    return {
        "notifications": [{
            "id": item.id,
            "case_id": item.case_id,
            "title": item.title,
            "message": item.message,
            "severity": item.severity,
            "is_read": item.is_read,
            "created_at": item.created_at.isoformat(),
        } for item in rows],
        "unread_count": unread_count or 0,
    }


@router.post("/notifications/{notification_id}/read")
async def mark_notification_read(
    notification_id: int,
    current: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    notification = await db.scalar(select(Notification).where(
        Notification.id == notification_id,
        Notification.user_id == current.id,
    ))
    if notification is None:
        raise HTTPException(404, "Notification not found")
    notification.is_read = True
    await db.commit()
    return {"id": notification.id, "is_read": notification.is_read}
