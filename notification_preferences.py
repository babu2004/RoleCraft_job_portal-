"""User-scoped in-app notification preference helpers."""


PREFERENCE_COLUMNS = {
    "job_alerts": "job_alerts_enabled",
    "interview_updates": "interview_updates_enabled",
    "application_updates": "application_updates_enabled",
}
DEFAULT_PREFERENCES = {column: True for column in PREFERENCE_COLUMNS.values()}


def notification_enabled(cursor, user_id, category):
    """Return preference state; users without a preference row retain current behavior."""
    column = PREFERENCE_COLUMNS.get(category)
    if not column:
        raise ValueError("Unsupported notification category.")
    cursor.execute(f"SELECT {column} AS enabled FROM user_notification_preferences WHERE user_id = ?;", (user_id,))
    row = cursor.fetchone()
    return True if not row else bool(row["enabled"])


def insert_application_notification(cursor, *, user_id, history_event_id):
    if not notification_enabled(cursor, user_id, "application_updates"):
        return False
    cursor.execute(
        """INSERT INTO application_notifications (history_event_id, user_id)
           VALUES (?, ?) ON CONFLICT(history_event_id) DO NOTHING;""",
        (history_event_id, user_id),
    )
    return True
