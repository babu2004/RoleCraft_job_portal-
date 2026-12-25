import os
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

class Config:
    ENVIRONMENT = os.getenv('FLASK_ENV', 'development').lower()
    TESTING = False

    SECRET_KEY = os.getenv('SECRET_KEY')
    if ENVIRONMENT == 'production':
        if not SECRET_KEY or len(SECRET_KEY) < 32:
            raise RuntimeError('Production requires a SECRET_KEY of at least 32 characters.')
    elif not SECRET_KEY:
        SECRET_KEY = 'development-only-key-do-not-use-in-production'

    SESSION_COOKIE_SECURE = ENVIRONMENT == 'production'
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'
    
    # Database Settings
    DB_HOST = os.getenv('DB_HOST', '127.0.0.1')
    DB_PORT = int(os.getenv('DB_PORT', 3306))
    DB_USER = os.getenv('DB_USER', 'root')
    DB_PASSWORD = os.getenv('DB_PASSWORD', '')
    DB_NAME = os.getenv('DB_NAME', 'smart_job_portal')
    
    # Upload Settings
    UPLOAD_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.getenv('UPLOAD_FOLDER', 'uploads/resumes'))
    MAX_CONTENT_LENGTH = int(os.getenv('MAX_CONTENT_LENGTH', 5 * 1024 * 1024))  # 5 MB max
    ALLOWED_EXTENSIONS = {'pdf'}


class TestConfig(Config):
    """Configuration that cannot connect to the regular application database."""
    TESTING = True
    ENVIRONMENT = 'testing'
    SECRET_KEY = os.getenv('TEST_SECRET_KEY', 'pytest-only-secret-key-not-for-deployment')
    SESSION_COOKIE_SECURE = False
    LOGIN_RATE_LIMIT = os.getenv('TEST_LOGIN_RATE_LIMIT', '5 per minute')
    DB_HOST = os.getenv('TEST_DB_HOST', '127.0.0.1')
    DB_PORT = int(os.getenv('TEST_DB_PORT', 3306))
    DB_USER = os.getenv('TEST_DB_USER', 'root')
    DB_PASSWORD = os.getenv('TEST_DB_PASSWORD', '')

    TEST_DB_NAME = os.getenv('TEST_DB_NAME')
    DB_NAME = TEST_DB_NAME
    if not TEST_DB_NAME:
        raise RuntimeError('TEST_DB_NAME must be explicitly configured for tests.')
    if TEST_DB_NAME == os.getenv('DB_NAME', 'smart_job_portal'):
        raise RuntimeError('TEST_DB_NAME must be different from DB_NAME.')
