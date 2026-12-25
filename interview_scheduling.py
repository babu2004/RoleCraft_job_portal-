"""Validation and database event helpers for employer interview scheduling."""

from datetime import date, datetime
from urllib.parse import urlsplit
from notification_preferences import notification_enabled


INTERVIEW_STATUSES = ("Scheduled", "Completed", "Cancelled", "Rescheduled")
INTERVIEW_MODES = ("Online", "Phone", "In-person")
REVIEW_BUCKETS = ("New", "Shortlisted", "Interview", "Hired", "Rejected")
NOTIFICATION_EVENTS = {"scheduled", "rescheduled", "cancelled"}


class InterviewValidationError(ValueError):
    """Raised when an employer review or interview form is invalid."""


def is_safe_meeting_url(value):
    details = str(value or "")
    try:
        parsed = urlsplit(details)
        port = parsed.port
        return bool(parsed.scheme == "https" and parsed.hostname and parsed.username is None
                    and parsed.password is None and not any(char.isspace() for char in details)
                    and (port is None or 1 <= port <= 65535))
    except ValueError:
        return False


def _clean(value, label, maximum, required=False):
    value = "".join(char for char in str(value or "") if char in "\n\r\t" or ord(char) >= 32).strip()
    if required and not value:
        raise InterviewValidationError(f"{label} is required.")
    if len(value) > maximum:
        raise InterviewValidationError(f"{label} must be {maximum} characters or fewer.")
    return value


def validate_review_form(form):
    bucket = form.get("review_bucket", "New")
    if bucket not in REVIEW_BUCKETS:
        raise InterviewValidationError("Choose a valid employer review label.")
    notes = _clean(form.get("review_notes"), "Private review notes", 5000)
    favorite = form.get("is_favorite") == "1"
    return bucket, notes, favorite


def validate_interview_form(form, now=None):
    mode = form.get("interview_mode", "")
    status = form.get("interview_status", "Scheduled")
    if mode not in INTERVIEW_MODES:
        raise InterviewValidationError("Choose Online, Phone, or In-person interview mode.")
    if status not in INTERVIEW_STATUSES:
        raise InterviewValidationError("Choose a valid interview status.")
    try:
        interview_date = date.fromisoformat(str(form.get("interview_date", "")))
        start_time = datetime.strptime(str(form.get("start_time", "")), "%H:%M").time()
        end_time = datetime.strptime(str(form.get("end_time", "")), "%H:%M").time()
    except (TypeError, ValueError):
        raise InterviewValidationError("Enter a valid interview date, start time, and end time.")
    if end_time <= start_time:
        raise InterviewValidationError("Interview end time must be later than the start time.")
    now = now or datetime.now()
    if status in {"Scheduled", "Rescheduled"} and datetime.combine(interview_date, start_time) <= now:
        raise InterviewValidationError("Scheduled interviews must start in the future.")
    if status == "Completed" and datetime.combine(interview_date, end_time) > now:
        raise InterviewValidationError("An interview can be marked Completed only after its end time.")
    details = _clean(form.get("meeting_details"), "Meeting URL, phone, or location", 500, required=True)
    if mode == "Online":
        if not is_safe_meeting_url(details):
            raise InterviewValidationError("Online interviews require a valid HTTPS meeting URL.")
    notes = _clean(form.get("interview_notes"), "Interview notes", 5000)
    event_note = _clean(form.get("event_note"), "Schedule history note", 1000)
    return {
        "interview_date": interview_date, "start_time": start_time, "end_time": end_time,
        "interview_mode": mode, "meeting_details": details,
        "interview_notes": notes, "interview_status": status, "event_note": event_note or None,
    }


def schedule_changed(existing, values):
    return any(existing.get(key) != values.get(key) for key in (
        "interview_date", "start_time", "end_time", "interview_mode", "meeting_details",
    ))


def insert_interview_history(cursor, *, interview_id, actor_id, event_type,
                             previous=None, current=None, note=None):
    cursor.execute(
        """INSERT INTO interview_schedule_history
           (interview_id, actor_id, event_type,
            previous_date, previous_start_time, previous_end_time, previous_mode,
            previous_details, previous_status,
            new_date, new_start_time, new_end_time, new_mode, new_details, new_status, note)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);""",
        (interview_id, actor_id, event_type,
         (previous or {}).get("interview_date"), (previous or {}).get("start_time"),
         (previous or {}).get("end_time"), (previous or {}).get("interview_mode"),
         (previous or {}).get("meeting_details"), (previous or {}).get("interview_status"),
         (current or {}).get("interview_date"), (current or {}).get("start_time"),
         (current or {}).get("end_time"), (current or {}).get("interview_mode"),
         (current or {}).get("meeting_details"), (current or {}).get("interview_status"), note),
    )
    return cursor.lastrowid


def insert_interview_notification(cursor, *, history_event_id, interview_id, user_id, event_type):
    if event_type not in NOTIFICATION_EVENTS:
        return False
    if not notification_enabled(cursor, user_id, "interview_updates"):
        return False
    cursor.execute(
        """INSERT INTO interview_notifications (history_event_id, interview_id, user_id, event_type)
           VALUES (?, ?, ?, ?) ON CONFLICT(history_event_id) DO NOTHING;""",
        (history_event_id, interview_id, user_id, event_type),
    )
    return True
