import os
import uuid

import pytest
import pymysql
from pymysql.cursors import DictCursor

# Ensure importing the normal Config base class cannot inherit a deployment mode.
os.environ['FLASK_ENV'] = 'testing'


@pytest.fixture(scope='session')
def test_database_settings():
    """Importing TestConfig fails closed unless TEST_DB_NAME is safe and explicit."""
    from config import TestConfig

    return TestConfig


@pytest.fixture
def app(test_database_settings, tmp_path, monkeypatch):
    # The route decorator reads this once when app.py is imported.
    monkeypatch.setenv('LOGIN_RATE_LIMIT', '5 per minute')
    from app import app as flask_app

    flask_app.config.update(
        TESTING=True,
        DB_HOST=test_database_settings.DB_HOST,
        DB_PORT=test_database_settings.DB_PORT,
        DB_USER=test_database_settings.DB_USER,
        DB_PASSWORD=test_database_settings.DB_PASSWORD,
        DB_NAME=test_database_settings.DB_NAME,
        SECRET_KEY=test_database_settings.SECRET_KEY,
        WTF_CSRF_ENABLED=True,
        WTF_CSRF_CHECK_DEFAULT=True,
        UPLOAD_FOLDER=str(tmp_path / 'resumes'),
        RATELIMIT_ENABLED=True,
    )
    os.makedirs(flask_app.config['UPLOAD_FOLDER'], exist_ok=True)
    yield flask_app


@pytest.fixture
def test_db(test_database_settings):
    """Use only the explicitly named test schema; never use Config.DB_NAME."""
    connection = pymysql.connect(
        host=test_database_settings.DB_HOST,
        port=test_database_settings.DB_PORT,
        user=test_database_settings.DB_USER,
        password=test_database_settings.DB_PASSWORD,
        database=test_database_settings.TEST_DB_NAME,
        charset='utf8mb4',
        cursorclass=DictCursor,
        autocommit=False,
    )
    try:
        yield connection
    finally:
        try:
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM users WHERE email LIKE 'phase1-test-%@example.test'")
            connection.commit()
        finally:
            connection.close()


@pytest.fixture
def client(app, test_db):
    # A unique address per test avoids unrelated tests consuming the login quota.
    test_client = app.test_client()
    test_client.environ_base['REMOTE_ADDR'] = f'198.51.100.{uuid.uuid4().int % 254 + 1}'
    return test_client


@pytest.fixture
def unique_email():
    return f"phase1-test-{uuid.uuid4().hex}@example.test"


def insert_user(connection, name, email, role, password='password123', active=1):
    from werkzeug.security import generate_password_hash

    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO users (name, email, password, role, is_active) VALUES (%s, %s, %s, %s, %s)",
            (name, email, generate_password_hash(password), role, active),
        )
        user_id = cursor.lastrowid
        if role == 'job_seeker':
            cursor.execute("INSERT INTO jobseeker_profiles (user_id) VALUES (%s)", (user_id,))
        elif role == 'employer':
            cursor.execute(
                "INSERT INTO companies (employer_id, company_name) VALUES (%s, %s)",
                (user_id, f'{name} Company'),
            )
    connection.commit()
    return user_id


@pytest.fixture
def make_user():
    return insert_user


def csrf_token(client, path):
    import re

    response = client.get(path)
    assert response.status_code == 200
    match = re.search(rb'name="csrf_token" value="([^"]+)"', response.data)
    assert match, f'No rendered CSRF token found at {path}'
    return match.group(1).decode()


@pytest.fixture
def token_for():
    return csrf_token


def login_as(client, email, password='password123'):
    token = csrf_token(client, '/login')
    return client.post('/login', data={
        'email': email,
        'password': password,
        'csrf_token': token,
    })


@pytest.fixture
def login():
    return login_as
