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
    env.pop('TEST_DATABASE_PATH', None)
    env['FLASK_ENV'] = 'testing'
    result = run_config_check(env, 'from config import TestConfig; TestConfig.validate()')
    assert result.returncode != 0
    assert 'TEST_DATABASE_PATH must be explicitly configured' in result.stderr


def test_test_configuration_rejects_application_database():
    env = os.environ.copy()
    env['FLASK_ENV'] = 'testing'
    env['DATABASE_PATH'] = str(Path(__file__).resolve().parents[1] / 'instance' / 'smart_job_portal.sqlite3')
    env['TEST_DATABASE_PATH'] = env['DATABASE_PATH']
    result = run_config_check(env, 'from config import TestConfig; TestConfig.validate()')
    assert result.returncode != 0
    assert 'TEST_DATABASE_PATH must be different from DATABASE_PATH' in result.stderr


def test_production_configuration_requires_secret_key():
    env = os.environ.copy()
    env['FLASK_ENV'] = 'production'
    env.pop('SECRET_KEY', None)
    result = run_config_check(env, 'from config import Config')
    assert result.returncode != 0
    assert 'Production requires a SECRET_KEY' in result.stderr


def test_test_config_uses_only_test_database_path():
    env = os.environ.copy()
    env.update({
        'FLASK_ENV': 'testing',
        'DATABASE_PATH': str(Path(__file__).resolve().parents[1] / 'instance' / 'application.sqlite3'),
        'TEST_DATABASE_PATH': str(Path(tempfile.gettempdir()) / 'smart_job_portal_isolated_test.sqlite3'),
    })
    statement = (
        'from config import TestConfig; TestConfig.validate(); '
        'from pathlib import Path; '
        "assert Path(TestConfig.DATABASE_PATH).name == 'smart_job_portal_isolated_test.sqlite3'; "
        "assert TestConfig.DATABASE_PATH != TestConfig._application_path"
    )
    result = run_config_check(env, statement)
    assert result.returncode == 0, result.stderr
