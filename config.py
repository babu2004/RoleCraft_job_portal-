import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent


class Config:
    ENVIRONMENT = os.getenv("FLASK_ENV", "development").lower()
    TESTING = False
    SECRET_KEY = os.getenv("SECRET_KEY")
    if ENVIRONMENT == "production":
        if not SECRET_KEY or len(SECRET_KEY) < 32:
            raise RuntimeError("Production requires a SECRET_KEY of at least 32 characters.")
    elif not SECRET_KEY:
        SECRET_KEY = "development-only-key-do-not-use-in-production"

    SESSION_COOKIE_SECURE = ENVIRONMENT == "production"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"

    DATABASE_PATH = os.getenv(
        "DATABASE_PATH", str(PROJECT_ROOT / "instance" / "smart_job_portal.sqlite3")
    )
    DATABASE_TIMEOUT = float(os.getenv("DATABASE_TIMEOUT", "30"))
    DATABASE_BUSY_TIMEOUT_MS = int(os.getenv("DATABASE_BUSY_TIMEOUT_MS", "30000"))
    SCHEMA_PATH = str(PROJECT_ROOT / "schema.sql")

    UPLOAD_FOLDER = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), os.getenv("UPLOAD_FOLDER", "uploads/resumes")
    )
    MAX_CONTENT_LENGTH = int(os.getenv("MAX_CONTENT_LENGTH", 5 * 1024 * 1024))
    ALLOWED_EXTENSIONS = {"pdf"}


class TestConfig(Config):
    """Test config is fail-closed: callers must name a separate SQLite file."""

    TESTING = True
    ENVIRONMENT = "testing"
    SECRET_KEY = os.getenv("TEST_SECRET_KEY", "pytest-only-secret-key-not-for-deployment")
    SESSION_COOKIE_SECURE = False
    LOGIN_RATE_LIMIT = os.getenv("TEST_LOGIN_RATE_LIMIT", "5 per minute")

    TEST_DATABASE_PATH = os.getenv("TEST_DATABASE_PATH")
    DATABASE_PATH = str(Path(TEST_DATABASE_PATH).expanduser().resolve()) if TEST_DATABASE_PATH else None
    _application_path = str(Path(Config.DATABASE_PATH).expanduser().resolve())

    @classmethod
    def validate(cls):
        """Fail closed when test settings are activated without a separate file."""
        if not cls.TEST_DATABASE_PATH or not cls.DATABASE_PATH:
            raise RuntimeError("TEST_DATABASE_PATH must be explicitly configured for tests.")
        if cls.DATABASE_PATH == cls._application_path:
            raise RuntimeError("TEST_DATABASE_PATH must be different from DATABASE_PATH.")
        return cls.DATABASE_PATH
