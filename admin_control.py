"""Small validation and append-only audit helpers for the admin control center."""

from datetime import date, datetime, time


class AdminValidationError(ValueError):
    """Raised when admin moderation input is invalid."""


def clean_admin_text(value, label, maximum):
    cleaned = "".join(char for char in str(value or "") if char in "\n\r\t" or ord(char) >= 32).strip()
    if len(cleaned) > maximum:
        raise AdminValidationError(f"{label} must be {maximum} characters or fewer.")
    return cleaned


def parse_optional_job_expiry(value, today=None):
    value = str(value or "").strip()
    if not value:
        return None
    try:
        expiry_date = date.fromisoformat(value)
    except ValueError as exc:
        raise AdminValidationError("Enter a valid job expiration date.") from exc
    if expiry_date < (today or date.today()):
        raise AdminValidationError("Job expiration date cannot be in the past.")
    return datetime.combine(expiry_date, time(23, 59, 59))


def insert_admin_audit(cursor, *, admin_id, action_type, entity_type, target_id, details=None):
    cursor.execute(
        """INSERT INTO admin_audit_logs
           (admin_user_id, action_type, entity_type, target_id, details)
           VALUES (?, ?, ?, ?, ?);""",
        (admin_id, action_type, entity_type, target_id, details),
    )
    return cursor.lastrowid
