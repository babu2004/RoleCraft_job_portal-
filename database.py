"""SQLite connection and query helpers for the Flask application and CLIs."""

import os
import sqlite3
from datetime import date, datetime, time

from flask import current_app, g


def _convert_datetime(value):
    return datetime.fromisoformat(value.decode("utf-8"))


def _convert_time(value):
    return time.fromisoformat(value.decode("utf-8"))


def _convert_date(value):
    return date.fromisoformat(value.decode("utf-8"))


sqlite3.register_adapter(datetime, lambda value: value.isoformat(sep=" "))
sqlite3.register_adapter(date, lambda value: value.isoformat())
sqlite3.register_adapter(time, lambda value: value.isoformat())
sqlite3.register_converter("DATE", _convert_date)
sqlite3.register_converter("DATETIME", _convert_datetime)
sqlite3.register_converter("TIMESTAMP", _convert_datetime)
sqlite3.register_converter("TIME", _convert_time)


class ContextCursor(sqlite3.Cursor):
    """Cursor that can be safely used in a ``with`` statement."""

    def __enter__(self):
        return self

    def __exit__(self, _type, _value, _traceback):
        self.close()
        return False


class Row(dict):
    """Name-addressable result row with the ``dict.get`` compatibility used by routes."""

    def __getitem__(self, key):
        if isinstance(key, int):
            return tuple(self.values())[key]
        return super().__getitem__(key)


def _row_factory(cursor, values):
    return Row((column[0], value) for column, value in zip(cursor.description, values))


class PortalConnection(sqlite3.Connection):
    """SQLite connection with context-managed cursors used by route code."""

    def cursor(self, factory=None):
        return super().cursor(factory or ContextCursor)


def connect_db(database_path, timeout=30, busy_timeout_ms=30000):
    """Open a configured SQLite connection with row access and FK checks."""
    database_path = os.fspath(database_path)
    if database_path != ":memory:":
        os.makedirs(os.path.dirname(os.path.abspath(database_path)), exist_ok=True)
    db = sqlite3.connect(
        database_path,
        timeout=float(timeout),
        detect_types=sqlite3.PARSE_DECLTYPES,
        factory=PortalConnection,
    )
    db.row_factory = _row_factory
    db.execute("PRAGMA foreign_keys = ON")
    db.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
    if database_path != ":memory:":
        db.execute("PRAGMA journal_mode = WAL")
    return db


def get_db():
    """Return the request-scoped SQLite connection with row-name access."""
    if "db" not in g:
        g.db = connect_db(
            current_app.config["DATABASE_PATH"],
            timeout=current_app.config.get("DATABASE_TIMEOUT", 30),
            busy_timeout_ms=current_app.config.get("DATABASE_BUSY_TIMEOUT_MS", 30000),
        )
    return g.db


def close_db(e=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def query_db(query, args=(), one=False, commit=False):
    db = get_db()
    cursor = db.cursor()
    try:
        cursor.execute(query, args)
        if commit:
            db.commit()
            return cursor.lastrowid
        rows = cursor.fetchall()
        return (rows[0] if rows else None) if one else rows
    finally:
        cursor.close()


def execute_db(query, args=()):
    db = get_db()
    cursor = db.cursor()
    try:
        cursor.execute(query, args)
        db.commit()
        return cursor.lastrowid if cursor.lastrowid else cursor.rowcount
    finally:
        cursor.close()


def init_db(database_path=None):
    """Apply the complete schema explicitly; existing data is preserved."""
    path = database_path or current_app.config["DATABASE_PATH"]
    if path != ":memory:":
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    try:
        schema_path = current_app.config.get("SCHEMA_PATH")
    except RuntimeError:
        schema_path = None
    schema_path = schema_path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql")
    connection = sqlite3.connect(path, timeout=30)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        with open(schema_path, "r", encoding="utf-8") as schema_file:
            connection.executescript(schema_file.read())
    finally:
        connection.close()
