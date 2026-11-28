"""Analyst queue, graph, report and human decision endpoints."""
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import UPLOAD_DIR, settings
from app.core.security import require_roles
from app.db.database import get_db
from app.db.models import AuditLog, HROfferRecord, Notification, OnboardingCase, User
from app.services.agent import run_trustguard_agent
from app.services.graph_engine import analyze_graph
from app.services.notifier import dispatch_case_alert


router = APIRouter(prefix="/api", tags=["analyst"])
analyst_guard = require_roles("ANALYST", "ADMIN")
SIMULATION_MEDIA = {
    "genuine": ("sample_id_genuine.png", "sample_selfie_genuine.png", False),
    "replay": ("sample_id_genuine.png", "sample_replay_video.mp4", True),
    "tampered_dob": ("sample_id_tampered.png", "sample_selfie_genuine.png", False),
}


@router.get("/queue")
async def queue(db: AsyncSession = Depends(get_db), current=Depends(analyst_guard)):
    rows = (await db.execute(select(OnboardingCase).order_by(OnboardingCase.created_at.desc()))).scalars().all()
    return [{
        "id": c.id,
        "external_ref": c.external_ref,
        "candidate_name": c.candidate_name,
        "email": c.email,
        "onboarding_type": c.onboarding_type,
        "status": c.status,
        "analyst_notes": c.analyst_notes,
        "risk_score": c.risk_score,
        "risk_label": c.risk_label,
        "decision": c.decision,
        "attempt_count": c.attempt_count,
        "max_attempts": settings.max_attempts,
        "form_data": c.form_data,
        "id_image_path": c.id_image_path,
        "photo_image_path": c.photo_image_path,
        "selfie_image_path": c.selfie_image_path,
        "ela_heatmap_path": c.ela_heatmap_path,
        "device_hash": c.device_hash,
        "ip_address": c.ip_address,
        "doc_id": c.doc_id,
        "face_hash": c.face_hash,
        "evidence": c.evidence,
        "audit_report": c.audit_report,
        "created_at": c.created_at.isoformat(),
    } for c in rows]


@router.get("/graph")
async def graph(db: AsyncSession = Depends(get_db), current=Depends(analyst_guard)):
    rows = (await db.execute(select(OnboardingCase))).scalars().all()
    cases = [{
        "external_ref": c.external_ref,
        "candidate_id": c.candidate_id,
        "email": c.email,
        "candidate_name": c.candidate_name,
        "status": c.status,
        "risk_score": c.risk_score,
        "device_hash": c.device_hash,
        "ip_address": c.ip_address,
        "doc_id": c.doc_id,
        "face_hash": c.face_hash,
        "created_at": c.created_at.isoformat(),
    } for c in rows]
    return analyze_graph(cases)


@router.get("/report/{case_id}")
async def report(case_id: int, db: AsyncSession = Depends(get_db), current=Depends(analyst_guard)):
    case = await db.get(OnboardingCase, case_id)
    if case is None:
        raise HTTPException(404, "Case not found")
    return {
        "case": {
            "id": case.id,
            "external_ref": case.external_ref,
            "candidate_name": case.candidate_name,
            "email": case.email,
            "onboarding_type": case.onboarding_type,
            "status": case.status,
            "analyst_notes": case.analyst_notes,
            "risk_score": case.risk_score,
            "risk_label": case.risk_label,
            "decision": case.decision,
            "attempt_count": case.attempt_count,
            "form_data": case.form_data,
            "evidence": case.evidence,
            "audit_report": case.audit_report,
            "created_at": case.created_at.isoformat(),
        },
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


class DecisionRequest(BaseModel):
    decision: str
    notes: str | None = None
    analyst_notes: str | None = None
    reason: str | None = None


@router.post("/decide/{case_id}")
async def decide(case_id: int, payload: DecisionRequest, db: AsyncSession = Depends(get_db), current=Depends(analyst_guard)):
    case = await db.get(OnboardingCase, case_id)
    if case is None:
        raise HTTPException(404, "Case not found")
    decision_aliases = {
        "APPROVE": "APPROVE",
        "APPROVED": "APPROVE",
        "REJECT": "REJECT",
        "REJECTED": "REJECT",
        "REQUEST_REUPLOAD": "REQUEST_REUPLOAD",
        "RECAPTURE": "REQUEST_REUPLOAD",
        "ESCALATE_ADMIN": "ESCALATE_ADMIN",
    }
    decision = decision_aliases.get(payload.decision.strip().upper())
    if decision is None:
        raise HTTPException(400, "Decision must be APPROVE, REJECT, REQUEST_REUPLOAD or ESCALATE_ADMIN")
    remarks = next(
        (value.strip() for value in (payload.notes, payload.analyst_notes, payload.reason) if value and value.strip()),
        "",
    )
    if decision == "ESCALATE_ADMIN" and len(remarks) < 8:
        raise HTTPException(400, "An escalation reason of at least 8 characters is required")
    if not remarks:
        remarks = {
            "APPROVE": "Approved by reviewer.",
            "REJECT": "Rejected by reviewer.",
            "REQUEST_REUPLOAD": "Please re-upload clear, readable ID and selfie/video documents.",
        }.get(decision, "")
    status_by_decision = {
        "APPROVE": "APPROVED",
        "REJECT": "REJECTED",
        "REQUEST_REUPLOAD": "RECAPTURE_REQUESTED",
        "ESCALATE_ADMIN": "ESCALATED_TO_ADMIN",
    }
    case.decision = decision
    case.status = status_by_decision[decision]
    case.analyst_notes = remarks
    case.evidence = {**(case.evidence or {}), "analyst_notes": remarks}
    case.updated_at = datetime.now(timezone.utc)
    if decision == "REQUEST_REUPLOAD" and case.candidate_id is not None:
        db.add(Notification(
            user_id=case.candidate_id,
            case_id=case.id,
            title="Re-upload requested",
            message=remarks,
            severity="WARNING",
        ))
    elif decision == "ESCALATE_ADMIN":
        admins = (await db.execute(select(User).where(User.role == "ADMIN", User.is_active.is_(True)))).scalars().all()
        for admin in admins:
            db.add(Notification(
                user_id=admin.id,
                case_id=case.id,
                title="Case escalated for review",
                message=remarks,
                severity="PRIORITY",
            ))
    db.add(AuditLog(
        case_id=case.id,
        actor=current.email,
        actor_role=current.role,
        action={
            "APPROVE": "CASE_APPROVED",
            "REJECT": "CASE_REJECTED",
            "REQUEST_REUPLOAD": "REUPLOAD_REQUESTED",
            "ESCALATE_ADMIN": "CASE_ESCALATED_TO_ADMIN",
        }[decision],
        details={"decision": decision, "notes": remarks},
    ))
    await db.commit()
    await db.refresh(case)
    return {"id": case.id, "decision": case.decision, "status": case.status, "notes": remarks}


class SimulationRequest(BaseModel):
    scenario: str


@router.post("/simulate-case")
async def simulate_case(
    payload: SimulationRequest,
    db: AsyncSession = Depends(get_db),
    current=Depends(analyst_guard),
):
    """Create realistic reviewer-only scenarios and run each through the full pipeline."""
    scenarios = {"genuine", "replay", "tampered_dob", "mule_ring"}
    if payload.scenario not in scenarios:
        raise HTTPException(400, "Scenario must be genuine, replay, tampered_dob or mule_ring")
    if payload.scenario == "mule_ring":
        specs = [
            ("Aarav Sharma", "1995-04-18", "EMPLOYEE"),
            ("Riya Patel", "1994-11-02", "CONTRACTOR"),
            ("Kabir Mehta", "1992-07-29", "CONTRACTOR"),
        ]
    else:
        specs = [("Aarav Sharma", "1995-04-18", "EMPLOYEE")]

    refs = []
    alerts = []
    for index, (candidate_name, dob, onboarding_type) in enumerate(specs):
        preset = "replay" if payload.scenario == "replay" else "tampered_dob" if payload.scenario == "tampered_dob" else "genuine"
        id_name, media_name, is_video = SIMULATION_MEDIA[preset]
        id_path, media_path = UPLOAD_DIR / id_name, UPLOAD_DIR / media_name
        if not id_path.is_file() or not media_path.is_file():
            raise HTTPException(503, "Demo evidence is unavailable; run the local demo seed command")

        reference = f"TG-SIM-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid4().hex[:8].upper()}"
        session_dir = UPLOAD_DIR / reference
        form_data = {
            "full_name": candidate_name,
            "dob": "1998-04-18" if preset == "tampered_dob" else dob,
            "employee_id": "HW-884201",
            "nationality": "India",
        }
        email = "candidate@demo.com" if payload.scenario != "mule_ring" else f"{reference.lower()}@example.test"
        offer = await db.scalar(select(HROfferRecord).where(HROfferRecord.candidate_email == email))
        ip_address = "192.0.2.44" if payload.scenario == "mule_ring" else f"192.0.2.{80 + index}"
        device_hash = "SIM-MULE-SHARED-DEVICE" if payload.scenario == "mule_ring" else f"SIM-{payload.scenario}-{uuid4().hex[:12]}"
        case = OnboardingCase(
            external_ref=reference,
            candidate_id=None,
            attempt_count=0,
            candidate_name=candidate_name,
            email=email,
            onboarding_type=onboarding_type,
            form_data=form_data,
            status="SUBMITTED",
            id_image_path=str(id_path),
            selfie_image_path=str(media_path),
            device_hash=device_hash,
            ip_address=ip_address,
            doc_id="HW-884201" if payload.scenario == "mule_ring" else f"SIM-{uuid4().hex[:10]}",
            offer_id=offer.offer_id if offer else None,
            virtual_cam_flag=payload.scenario == "replay",
            risk_score=0.0,
            risk_label="PENDING",
        )
        db.add(case)
        await db.flush()
        all_rows = (await db.execute(select(OnboardingCase))).scalars().all()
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
        } for row in all_rows]
        state = await run_trustguard_agent({
            "case_id": case.id,
            "external_ref": reference,
            "candidate_name": candidate_name,
            "form_data": form_data,
            "id_image_path": str(id_path),
            "selfie_image_path": str(media_path),
            "session_dir": str(session_dir),
            "challenge_type": "TURN_LEFT",
            "virtual_cam_flag": case.virtual_cam_flag,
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
        case.status = "HOLD" if state["risk_label"] == "HIGH_RISK_HOLD" else "REVIEW"
        case.face_hash = state.get("face_hash")
        case.ela_heatmap_path = state["evidence"]["document"].get("ela_heatmap_path")
        case.evidence = {
            **state["evidence"],
            "hr_offer": state.get("hr_offer_evidence", {}),
            "risk_signals": state.get("weighted_components", {}),
            "graph": state.get("graph", {}),
        }
        case.audit_report = state["audit_report"]
        case.updated_at = datetime.now(timezone.utc)
        db.add(AuditLog(
            case_id=case.id,
            actor=current.email,
            action="ANALYST_SIMULATION_CREATED",
            details={"scenario": payload.scenario, "risk_score": case.risk_score, "risk_label": case.risk_label},
        ))
        refs.append(reference)
        if case.risk_label != "APPROVE_PROVISIONING":
            alerts.append({
                "external_ref": case.external_ref,
                "candidate_name": case.candidate_name,
                "risk_score": case.risk_score,
                "risk_label": case.risk_label,
                "hr_offer_evidence": state.get("hr_offer_evidence", {}),
            })
        await db.flush()

    await db.commit()
    for alert in alerts:
        await dispatch_case_alert(alert)
    return {"scenario": payload.scenario, "created": len(refs), "case_refs": refs}
