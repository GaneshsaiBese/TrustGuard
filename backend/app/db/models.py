"""SQLAlchemy models for users, onboarding cases, graph edges and audit data."""
from datetime import datetime, timezone
from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(255))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(32), default="CANDIDATE")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    notification_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    email_alerts: Mapped[bool] = mapped_column(Boolean, default=True)
    status_alerts: Mapped[bool] = mapped_column(Boolean, default=True)
    token_version: Mapped[int] = mapped_column(Integer, default=0)
    biometric_consent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    biometric_consent_policy: Mapped[str | None] = mapped_column(String(32), nullable=True)
    raw_biometrics_purged_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class HROfferRecord(Base):
    """Authoritative offer details used for onboarding cross-checks."""
    __tablename__ = "hr_offer_records"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    candidate_email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    offer_id: Mapped[str] = mapped_column(String(64), unique=True)
    expected_name: Mapped[str] = mapped_column(String(255))
    expected_dob: Mapped[str] = mapped_column(String(32))
    department: Mapped[str] = mapped_column(String(128))
    role_title: Mapped[str] = mapped_column(String(128))
    joining_date: Mapped[str] = mapped_column(String(32))


class MediaUpload(Base):
    """Track upload ownership independently of opaque UUID storage paths."""
    __tablename__ = "media_uploads"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    file_path: Mapped[str] = mapped_column(String(512), unique=True)
    kind: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    token: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used: Mapped[bool] = mapped_column(Boolean, default=False)


class OnboardingCase(Base):
    __tablename__ = "onboarding_cases"
    __table_args__ = (
        Index(
            "uq_onboarding_candidate_attempt",
            "candidate_id",
            "attempt_count",
            unique=True,
            sqlite_where=text("attempt_count > 0"),
        ),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    external_ref: Mapped[str] = mapped_column(String(64), unique=True)
    candidate_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    candidate_name: Mapped[str] = mapped_column(String(255))
    email: Mapped[str] = mapped_column(String(255))
    onboarding_type: Mapped[str] = mapped_column(String(32), default="EMPLOYEE")
    form_data: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="SUBMITTED")
    analyst_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    risk_score: Mapped[float] = mapped_column(Float, default=0.0)
    risk_label: Mapped[str] = mapped_column(String(32), default="PENDING")
    decision: Mapped[str | None] = mapped_column(String(32), nullable=True)
    id_image_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    photo_image_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    selfie_image_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    ela_heatmap_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    device_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    doc_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    offer_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    face_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    raw_biometrics_purged_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    virtual_cam_flag: Mapped[bool] = mapped_column(Boolean, default=False)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    audit_report: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))


class GraphEdge(Base):
    __tablename__ = "graph_edges"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_ref: Mapped[str] = mapped_column(String(64), index=True)
    target_ref: Mapped[str] = mapped_column(String(64), index=True)
    edge_type: Mapped[str] = mapped_column(String(32))
    weight: Mapped[float] = mapped_column(Float, default=1.0)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int | None] = mapped_column(ForeignKey("onboarding_cases.id"), nullable=True)
    actor: Mapped[str] = mapped_column(String(255))
    actor_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    action: Mapped[str] = mapped_column(String(64))
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("onboarding_cases.id"), index=True)
    title: Mapped[str] = mapped_column(String(255))
    message: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(32), default="INFO")
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))


class SystemConfig(Base):
    __tablename__ = "system_config"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(128), unique=True)
    value: Mapped[str] = mapped_column(Text)
