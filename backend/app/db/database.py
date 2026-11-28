"""Async SQLite database engine and session management."""
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from app.core.config import DATABASE_PATH
from app.db.models import Base


engine = create_async_engine(
    f"sqlite+aiosqlite:///{DATABASE_PATH}",
    connect_args={"check_same_thread": False},
)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def init_db() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        await connection.run_sync(_migrate_existing_schema)


def _migrate_existing_schema(connection) -> None:
    """Apply additive SQLite migrations for databases created by earlier demo builds."""
    migrations = {
        "users": {
            "last_login_at": "DATETIME",
            "notification_email": "VARCHAR(255)",
            "email_alerts": "BOOLEAN NOT NULL DEFAULT 1",
            "status_alerts": "BOOLEAN NOT NULL DEFAULT 1",
            "token_version": "INTEGER NOT NULL DEFAULT 0",
            "biometric_consent_at": "DATETIME",
            "biometric_consent_policy": "VARCHAR(32)",
            "raw_biometrics_purged_at": "DATETIME",
        },
        "onboarding_cases": {
            "attempt_count": "INTEGER NOT NULL DEFAULT 0",
            "offer_id": "VARCHAR(64)",
            "face_hash": "VARCHAR(64)",
            "raw_biometrics_purged_at": "DATETIME",
            "analyst_notes": "TEXT",
            "photo_image_path": "VARCHAR(512)",
        },
        "audit_logs": {
            "actor_role": "VARCHAR(32)",
        },
    }
    for table, columns in migrations.items():
        present = {row[1] for row in connection.exec_driver_sql(f"PRAGMA table_info({table})")}
        for column, definition in columns.items():
            if column not in present:
                connection.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    legacy_attempts = connection.exec_driver_sql(
        "SELECT id, candidate_id FROM onboarding_cases "
        "WHERE candidate_id IS NOT NULL AND attempt_count = 0 "
        "AND external_ref GLOB 'TG-[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9][0-9][0-9]' "
        "ORDER BY candidate_id, created_at, id"
    ).fetchall()
    next_attempt: dict[int, int] = {
        candidate_id: max_attempt
        for candidate_id, max_attempt in connection.exec_driver_sql(
            "SELECT candidate_id, MAX(attempt_count) FROM onboarding_cases "
            "WHERE candidate_id IS NOT NULL AND attempt_count > 0 GROUP BY candidate_id"
        ).fetchall()
    }
    for case_id, candidate_id in legacy_attempts:
        next_attempt[candidate_id] = next_attempt.get(candidate_id, 0) + 1
        connection.exec_driver_sql(
            "UPDATE onboarding_cases SET attempt_count = ? WHERE id = ?",
            (next_attempt[candidate_id], case_id),
        )
    connection.exec_driver_sql(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_onboarding_candidate_attempt "
        "ON onboarding_cases(candidate_id, attempt_count) WHERE attempt_count > 0"
    )


async def get_db():
    async with AsyncSessionLocal() as session:
        yield session
