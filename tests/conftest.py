import os
import uuid
import importlib
import sqlite3
from pathlib import Path

import pytest

# Ensure importing the normal Config base class cannot inherit a deployment mode.
os.environ['FLASK_ENV'] = 'testing'


@pytest.fixture
def test_database_settings(tmp_path, monkeypatch):
    """Give each test a new SQLite file; no application/default path is used."""
    path = (tmp_path / 'isolated-test.sqlite3').resolve()
    monkeypatch.setenv('TEST_DATABASE_PATH', str(path))
    import config
    config = importlib.reload(config)
    config.TestConfig.validate()
    return config.TestConfig


@pytest.fixture
def app(test_database_settings, tmp_path, monkeypatch):
    # The route decorator reads this once when app.py is imported.
    monkeypatch.setenv('LOGIN_RATE_LIMIT', '5 per minute')
    from app import app as flask_app

    flask_app.config.update(
        TESTING=True,
        DATABASE_PATH=test_database_settings.DATABASE_PATH,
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
    """Open the same test-only SQLite file used by the Flask fixture."""
    from database import connect_db
    connection = connect_db(test_database_settings.DATABASE_PATH)
    schema_path = Path(__file__).resolve().parents[1] / 'schema.sql'
    with schema_path.open('r', encoding='utf-8') as schema_file:
        connection.executescript(schema_file.read())
    try:
        yield connection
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
            "INSERT INTO users (name, email, password, role, is_active) VALUES (?, ?, ?, ?, ?)",
            (name, email, generate_password_hash(password), role, active),
        )
        user_id = cursor.lastrowid
        if role == 'job_seeker':
            cursor.execute("INSERT INTO jobseeker_profiles (user_id) VALUES (?)", (user_id,))
        elif role == 'employer':
            cursor.execute(
                "INSERT INTO companies (employer_id, company_name) VALUES (?, ?)",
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
