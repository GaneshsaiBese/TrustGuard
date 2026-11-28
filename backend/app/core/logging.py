"""Loguru logging setup."""
import sys
from pathlib import Path
from loguru import logger


def configure_logging() -> None:
    """Configure console and local rotating audit logs."""
    log_dir = Path(__file__).resolve().parents[3] / "data" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    logger.remove()
    logger.add(sys.stderr, level="INFO", enqueue=True)
    logger.add(log_dir / "trustguard.log", rotation="10 MB", retention="30 days", level="INFO", enqueue=True)
