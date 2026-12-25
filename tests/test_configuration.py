import os
import subprocess
import sys
import tempfile
from pathlib import Path


def run_config_check(env, statement):
    env['PYTHON_DOTENV_DISABLED'] = 'true'
    project_root = str(Path(__file__).resolve().parents[1])
    env['PYTHONPATH'] = project_root + os.pathsep + env.get('PYTHONPATH', '')
    with tempfile.TemporaryDirectory() as clean_cwd:
        return subprocess.run(
            [sys.executable, '-c', statement],
            env=env,
            cwd=clean_cwd,
            capture_output=True,
            text=True,
        )


def test_test_configuration_requires_explicit_database():
    env = os.environ.copy()
    env.pop('TEST_DB_NAME', None)
    env['FLASK_ENV'] = 'testing'
    result = run_config_check(env, 'from config import TestConfig')
    assert result.returncode != 0
    assert 'TEST_DB_NAME must be explicitly configured' in result.stderr


def test_test_configuration_rejects_application_database():
    env = os.environ.copy()
    env['FLASK_ENV'] = 'testing'
    env['DB_NAME'] = 'smart_job_portal'
    env['TEST_DB_NAME'] = 'smart_job_portal'
    result = run_config_check(env, 'from config import TestConfig')
    assert result.returncode != 0
    assert 'TEST_DB_NAME must be different from DB_NAME' in result.stderr


def test_production_configuration_requires_secret_key():
    env = os.environ.copy()
    env['FLASK_ENV'] = 'production'
    env.pop('SECRET_KEY', None)
    result = run_config_check(env, 'from config import Config')
    assert result.returncode != 0
    assert 'Production requires a SECRET_KEY' in result.stderr


def test_test_config_uses_only_test_connection_variables():
    env = os.environ.copy()
    env.update({
        'FLASK_ENV': 'testing',
        'DB_NAME': 'smart_job_portal',
        'DB_HOST': 'application-host.invalid',
        'DB_USER': 'application-user',
        'DB_PASSWORD': 'do-not-use',
        'TEST_DB_NAME': 'smart_job_portal_test',
        'TEST_DB_HOST': 'test-host.invalid',
        'TEST_DB_PORT': '3307',
        'TEST_DB_USER': 'test-user',
        'TEST_DB_PASSWORD': 'test-only',
    })
    statement = (
        'from config import TestConfig; '
        "assert TestConfig.DB_NAME == 'smart_job_portal_test'; "
        "assert TestConfig.DB_HOST == 'test-host.invalid'; "
        "assert TestConfig.DB_PORT == 3307; "
        "assert TestConfig.DB_USER == 'test-user'; "
        "assert TestConfig.DB_PASSWORD == 'test-only'"
    )
    result = run_config_check(env, statement)
    assert result.returncode == 0, result.stderr
