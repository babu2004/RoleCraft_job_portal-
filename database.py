import pymysql
from pymysql.cursors import DictCursor
from flask import current_app, g

def get_db():
    """
    Returns a MySQL database connection, stored on Flask's 'g' request context.
    Ensures a single connection per request, automatically cleaned up when teardown runs.
    """
    if 'db' not in g:
        g.db = pymysql.connect(
            host=current_app.config['DB_HOST'],
            port=current_app.config['DB_PORT'],
            user=current_app.config['DB_USER'],
            password=current_app.config['DB_PASSWORD'],
            database=current_app.config['DB_NAME'],
            charset='utf8mb4',
            cursorclass=DictCursor,
            autocommit=False
        )
    return g.db

def close_db(e=None):
    """
    Closes the database connection at the end of the request.
    """
    db = g.pop('db', None)
    if db is not None:
        db.close()

def query_db(query, args=(), one=False, commit=False):
    """
    Helper function to execute parameterized SQL queries safely.
    Returns:
      - A single dict if one=True
      - A list of dicts if one=False and commit=False
      - The lastrowid or affected rows count if commit=True
    """
    db = get_db()
    with db.cursor() as cursor:
        cursor.execute(query, args)
        if commit:
            db.commit()
            return cursor.lastrowid
        rv = cursor.fetchall()
        return (rv[0] if rv else None) if one else rv

def execute_db(query, args=()):
    """
    Executes an UPDATE/DELETE/INSERT query and commits changes.
    Returns the cursor.rowcount or lastrowid.
    """
    db = get_db()
    with db.cursor() as cursor:
        cursor.execute(query, args)
        db.commit()
        return cursor.lastrowid if cursor.lastrowid else cursor.rowcount
