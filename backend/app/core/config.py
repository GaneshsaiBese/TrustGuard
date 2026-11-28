"""Application configuration for local-first and optional Azure integration."""
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


_module_path = Path(__file__).resolve()
_candidate_root = _module_path.parents[3]
WORKSPACE_ROOT = _candidate_root if (_candidate_root / "frontend").is_dir() else _module_path.parents[2]
DATA_DIR = WORKSPACE_ROOT / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
DATABASE_PATH = DATA_DIR / "kyc_defense.db"


class Settings(BaseSettings):
    app_name: str = "Hexaware TrustGuard"
    app_env: str = "development"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    jwt_secret: str = "hexaware-trustguard-local-development-secret"
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 480
    azure_openai_api_key: str = ""
    azure_openai_endpoint: str = ""
    azure_openai_deployment: str = "gpt-5"
    teams_webhook_url: str = ""
    approve_threshold: float = 0.25
    review_threshold: float = 0.65
    biometric_retention_days: int = 365
    enforce_max_attempts: bool = False
    max_attempts: int = 5

    model_config = SettingsConfigDict(env_file=str(WORKSPACE_ROOT / ".env"), extra="ignore")


settings = Settings()
DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
