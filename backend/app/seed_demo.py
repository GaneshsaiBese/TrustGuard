"""Seed local demo users, synthetic evidence and realistic onboarding cases."""
import asyncio
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw
from sqlalchemy import delete, select

from app.core.config import UPLOAD_DIR
from app.core.security import hash_password
from app.db.database import AsyncSessionLocal, init_db
from app.db.models import AuditLog, GraphEdge, HROfferRecord, MediaUpload, Notification, OnboardingCase, PasswordResetToken, SystemConfig, User


def _draw_sample_id(path: Path, dob: str) -> None:
    """Create a legible synthetic employee ID with the supplied DOB."""
    id_img = Image.new("RGB", (800, 500), "#eef4fb")
    draw = ImageDraw.Draw(id_img)
    draw.rounded_rectangle((30, 30, 770, 470), radius=24, fill="#ffffff", outline="#0052CC", width=5)
    draw.text((60, 70), "HEXAWARE TRUSTGUARD", fill="#002B5C")
    draw.rectangle((60, 130, 260, 390), fill="#dce8f6", outline="#0052CC")
    selfie = _draw_synthetic_selfie()
    portrait = cv2.cvtColor(selfie[65:360, 210:430], cv2.COLOR_BGR2RGB)
    portrait_image = Image.fromarray(portrait).resize((196, 256), Image.Resampling.LANCZOS)
    id_img.paste(portrait_image, (62, 132))
    draw.text((300, 150), "EMPLOYEE ID", fill="#002B5C")
    draw.text((300, 210), "Name: Aarav Sharma", fill="#111111")
    draw.text((300, 260), f"DOB: {dob}", fill="#111111")
    draw.text((300, 310), "ID: HW-884201", fill="#111111")
    draw.text((300, 360), "Nationality: India", fill="#111111")
    id_img.save(path)


def _draw_synthetic_selfie(frame_index: int = 0, replay: bool = False) -> np.ndarray:
    """Create generated face media with subtle texture and optional screen-replay artifacts."""
    selfie = np.full((480, 640, 3), (170, 182, 194), dtype=np.uint8)
    center_x = 320 + (10 if frame_index % 4 == 1 else -10 if frame_index % 4 == 3 else 0)
    cv2.ellipse(selfie, (center_x, 210), (105, 135), 0, 0, 360, (166, 189, 210), -1)
    cv2.ellipse(selfie, (center_x, 220), (85, 115), 0, 0, 360, (205, 169, 145), -1)
    eye_y = 195 if frame_index % 6 != 3 else 202
    cv2.circle(selfie, (center_x - 35, eye_y), 10 if eye_y == 195 else 3, (55, 55, 55), -1)
    cv2.circle(selfie, (center_x + 35, eye_y), 10 if eye_y == 195 else 3, (55, 55, 55), -1)
    cv2.ellipse(selfie, (center_x, 260), (30, 12 + (frame_index % 3) * 2), 0, 0, 180, (120, 70, 70), 4)
    noise = np.random.default_rng(frame_index + 22).normal(0, 3.0, selfie.shape).astype(np.int16)
    selfie = np.clip(selfie.astype(np.int16) + noise, 0, 255).astype(np.uint8)
    if replay:
        for x in range(0, selfie.shape[1], 4):
            shade = 25 if (x // 4) % 2 else 245
            cv2.line(selfie, (x, 0), (x, selfie.shape[0]), (shade, shade, shade), 1)
        for y in range(0, selfie.shape[0], 4):
            shade = 25 if (y // 4) % 2 else 245
            cv2.line(selfie, (0, y), (selfie.shape[1], y), (shade, shade, shade), 1)
        cv2.rectangle(selfie, (center_x - 110 + frame_index % 3, 70), (center_x + 110 + frame_index % 3, 350), (80, 150, 210), 2)
    return selfie


def _make_synthetic_images() -> tuple[Path, Path]:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    id_path = UPLOAD_DIR / "sample_id.png"
    selfie_path = UPLOAD_DIR / "sample_selfie.png"
    genuine_id = UPLOAD_DIR / "sample_id_genuine.png"
    tampered_id = UPLOAD_DIR / "sample_id_tampered.png"
    genuine_selfie = UPLOAD_DIR / "sample_selfie_genuine.png"
    replay_video = UPLOAD_DIR / "sample_replay_video.mp4"
    _draw_sample_id(id_path, "1995-04-18")
    _draw_sample_id(genuine_id, "1995-04-18")
    _draw_sample_id(tampered_id, "1998-04-18")
    cv2.imwrite(str(selfie_path), _draw_synthetic_selfie())
    cv2.imwrite(str(genuine_selfie), _draw_synthetic_selfie())

    writer = cv2.VideoWriter(
        str(replay_video),
        cv2.VideoWriter_fourcc(*"mp4v"),
        8.0,
        (640, 480),
    )
    if not writer.isOpened():
        writer.release()
        raise RuntimeError("OpenCV cannot create the generated MP4 sample on this machine")
    for frame_index in range(24):
        writer.write(_draw_synthetic_selfie(frame_index, replay=True))
    writer.release()
    return id_path, selfie_path


async def seed_demo(reset: bool = False) -> dict:
    await init_db()
    id_path, selfie_path = _make_synthetic_images()
    async with AsyncSessionLocal() as db:
        if reset:
            for model in (Notification, AuditLog, PasswordResetToken, GraphEdge, HROfferRecord, OnboardingCase, MediaUpload, User, SystemConfig):
                await db.execute(delete(model))
            await db.commit()

        users = [
            ("candidate@demo.com", "Demo Candidate", "CANDIDATE"),
            ("analyst@hexaware.com", "Hexaware Analyst", "ANALYST"),
            ("admin@hexaware.com", "Hexaware Administrator", "ADMIN"),
        ]
        for email, name, role in users:
            existing = await db.scalar(select(User).where(User.email == email))
            if existing is None:
                db.add(User(email=email, full_name=name, password_hash=hash_password("Hexaware@123"), role=role, is_active=True))
        await db.commit()
        candidate = await db.scalar(select(User).where(User.email == "candidate@demo.com"))
        offer = await db.scalar(select(HROfferRecord).where(HROfferRecord.candidate_email == candidate.email))
        if offer is None:
            db.add(HROfferRecord(
                candidate_email=candidate.email,
                offer_id="HW-OFFER-2026-001",
                expected_name="Aarav Sharma",
                expected_dob="1995-04-18",
                department="Digital Operations",
                role_title="Software Engineer",
                joining_date="2026-08-03",
            ))
            await db.commit()

        existing_cases = (await db.execute(select(OnboardingCase))).scalars().all()
        if existing_cases:
            await db.commit()
            return {"users": 3, "cases": len(existing_cases), "reset": reset}

        case_specs = [
            ("TG-2026-1001", "Aarav Sharma", "aarav.sharma@hexaware.com", "Verified Hire", "APPROVED", "APPROVE_PROVISIONING", 0.18,
             {"full_name": "Aarav Sharma", "dob": "1995-04-18", "employee_id": "HW-884201", "nationality": "India"},
             {"document": {"ocr_text": "Aarav Sharma DOB 1995-04-18 HW-884201", "mismatch_count": 0, "ela_severity": 0.05, "face_similarity": 0.82, "ocr_diff": {}, "ela_heatmap_path": str(UPLOAD_DIR / "ela_verified.png")},
              "liveness": {"face_detected": True, "liveness_score": 0.91, "replay_risk": 0.09, "virtual_cam": False}},
             "device-A101", "10.20.30.41", "HW-884201"),
            ("TG-2026-1002", "Priya Iyer", "priya.iyer@hexaware.com", "Deepfake Proxy Selfie Replay", "HOLD", "HIGH_RISK_HOLD", 0.82,
             {"full_name": "Priya Iyer", "dob": "1992-11-06", "employee_id": "HW-772118", "nationality": "India"},
             {"document": {"ocr_text": "Priya Iyer DOB 1992-11-06 HW-772118", "mismatch_count": 0, "ela_severity": 0.08, "face_similarity": 0.41, "ocr_diff": {}, "ela_heatmap_path": str(UPLOAD_DIR / "ela_proxy.png")},
              "liveness": {"face_detected": True, "liveness_score": 0.18, "replay_risk": 0.82, "virtual_cam": True}},
             "device-PROXY-9", "10.20.30.77", "HW-772118"),
            ("TG-2026-1003", "Rohan Mehta", "rohan.mehta@hexaware.com", "Forged ID / Tampered DOB", "REVIEW", "RECAPTURE_OR_REVIEW", 0.64,
             {"full_name": "Rohan Mehta", "dob": "1988-02-14", "employee_id": "HW-553092", "nationality": "India"},
             {"document": {"ocr_text": "Rohan Mehta DOB 1998-02-14 HW-553092", "mismatch_count": 2, "ela_severity": 0.78, "face_similarity": 0.58, "ocr_diff": {}, "ela_heatmap_path": str(UPLOAD_DIR / "ela_forged.png")},
              "liveness": {"face_detected": True, "liveness_score": 0.72, "replay_risk": 0.28, "virtual_cam": False}},
             "device-R331", "10.20.31.12", "HW-553092"),
            ("TG-2026-1004", "Synthetic Contractor A", "contractor-a@demo.com", "3-node Synthetic Contractor Mule Ring", "HOLD", "HIGH_RISK_HOLD", 0.76,
             {"full_name": "Synthetic Contractor A", "dob": "1990-01-01", "employee_id": "CON-1044", "nationality": "India"},
             {"document": {"ocr_text": "Synthetic Contractor A DOB 1990-01-01", "mismatch_count": 1, "ela_severity": 0.22, "face_similarity": 0.50, "ocr_diff": {}, "ela_heatmap_path": str(UPLOAD_DIR / "ela_mule.png")},
              "liveness": {"face_detected": True, "liveness_score": 0.46, "replay_risk": 0.54, "virtual_cam": True}},
             "SHARED-MULE-DEVICE", "10.20.99.8", "CON-1044"),
        ]
        for ref, name, email, scenario, status, label, score, form, evidence, device, ip, docid in case_specs:
            heatmap = evidence["document"]["ela_heatmap_path"]
            heat = Image.new("RGB", (640, 400), "#dce8f6")
            heat.save(heatmap)
            case = OnboardingCase(
                external_ref=ref, candidate_id=candidate.id, candidate_name=name, email=email,
                onboarding_type="CONTRACTOR" if "Contractor" in scenario else "EMPLOYEE",
                form_data=form, status=status, risk_score=score, risk_label=label,
                decision="APPROVED" if status == "APPROVED" else None,
                id_image_path=str(id_path), selfie_image_path=str(selfie_path), ela_heatmap_path=heatmap,
                device_hash=device, ip_address=ip, doc_id=docid, virtual_cam_flag=evidence["liveness"]["virtual_cam"],
                evidence=evidence,
                audit_report={"narrative": f"{scenario}: seeded enterprise audit report. Deterministic risk disposition is {label}.", "provider": "deterministic-local", "summary": scenario},
            )
            db.add(case)
        await db.commit()
        for ref in ("TG-2026-1005", "TG-2026-1006", "TG-2026-1007"):
            db.add(OnboardingCase(
                external_ref=ref, candidate_id=candidate.id, candidate_name=f"Synthetic Contractor {ref[-1]}",
                email=f"{ref.lower()}@demo.com", onboarding_type="CONTRACTOR", form_data={"full_name": f"Synthetic Contractor {ref[-1]}"},
                status="HOLD", risk_score=0.71, risk_label="HIGH_RISK_HOLD", device_hash="SHARED-MULE-DEVICE",
                ip_address="10.20.99.8", doc_id=f"CON-{ref[-1]}",
                id_image_path=str(id_path), selfie_image_path=str(selfie_path),
                evidence={"document": {"mismatch_count": 1, "ela_severity": 0.20, "face_similarity": 0.48},
                          "liveness": {"replay_risk": 0.50, "virtual_cam": True}},
                audit_report={"narrative": "Synthetic contractor mule-ring member; shared device and IP indicators require hold.", "provider": "deterministic-local"},
            ))
        await db.commit()
        return {"users": 3, "cases": 7, "reset": reset}


if __name__ == "__main__":
    print(asyncio.run(seed_demo(reset=False)))
