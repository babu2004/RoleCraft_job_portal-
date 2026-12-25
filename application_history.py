"""Validation and transaction-friendly writes for application status history."""

from application_tracker import PIPELINE_STATUSES


class HistoryValidationError(ValueError):
    """Raised when a status event note is invalid."""


def validate_history_note(value):
    note = "".join(char for char in str(value or "") if char in "\n\r\t" or ord(char) >= 32).strip()
    if len(note) > 1000:
        raise HistoryValidationError("Status note must be 1000 characters or fewer.")
    return note or None


def insert_status_history(cursor, *, user_id, application_type, new_status,
                          previous_status=None, application_id=None,
                          tracker_id=None, note=None):
    """Insert one real transition; callers include it in their write transaction."""
    if application_type not in {"internal", "external"}:
        raise HistoryValidationError("Invalid application type.")
    if new_status not in PIPELINE_STATUSES:
        raise HistoryValidationError("Choose a valid application status.")
    if previous_status is not None and previous_status not in PIPELINE_STATUSES:
        raise HistoryValidationError("Previous application status is invalid.")
    if previous_status == new_status:
        return False
    if application_type == "internal" and (application_id is None or tracker_id is not None):
        raise HistoryValidationError("Internal history requires an application ID.")
    if application_type == "external" and (tracker_id is None or application_id is not None):
        raise HistoryValidationError("External history requires a tracker ID.")
    cursor.execute(
        """INSERT INTO application_status_history
           (jobseeker_id, application_type, application_id, tracker_id,
            previous_status, new_status, note)
           VALUES (?, ?, ?, ?, ?, ?, ?);""",
        (user_id, application_type, application_id, tracker_id,
         previous_status, new_status, validate_history_note(note)),
    )
    return True
