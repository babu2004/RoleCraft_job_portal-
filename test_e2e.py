"""Compatibility entry point for the pytest suite.

Run python -m pytest -q. Tests create isolated temporary SQLite databases
and never use the application's configured database file.
"""
