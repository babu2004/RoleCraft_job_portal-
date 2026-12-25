"""Personal tracker presentation and validation helpers."""

from datetime import date, datetime, timedelta
from urllib.parse import urlsplit


PIPELINE_STATUSES = ("Applied", "Under Review", "Interview", "Offer", "Rejected", "Withdrawn")
INTERNAL_SEEKER_STATUSES = {"Interview", "Withdrawn"}
EMPLOYER_STATUS_MAP = {
    "Pending": "Applied",
    "Shortlisted": "Under Review",
    "Selected": "Offer",
    "Rejected": "Rejected",
}


class TrackerValidationError(ValueError):
    """Raised when tracker input is invalid."""


def is_safe_application_url(value):
    try:
        parsed = urlsplit(str(value or ""))
        port = parsed.port
        return bool(
            parsed.scheme in {"http", "https"} and parsed.hostname
            and not any(char.isspace() for char in str(value or ""))
            and parsed.username is None and parsed.password is None
            and (port is None or (parsed.scheme == "https" and port == 443) or (parsed.scheme == "http" and port == 80))
        )
    except ValueError:
        return False


def parse_optional_date(value, field_name="Date"):
    value = (value or "").strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise TrackerValidationError(f"Enter a valid {field_name.lower()}.") from exc


def _clean_text(value, label, maximum, required=False):
    value = "".join(char for char in str(value or "") if char in "\n\r\t" or ord(char) >= 32).strip()
    if required and not value:
        raise TrackerValidationError(f"{label} is required.")
    if len(value) > maximum:
        raise TrackerValidationError(f"{label} must be {maximum} characters or fewer.")
    return value


def validate_external_application(form):
    title = _clean_text(form.get("job_title"), "Job title", 150, required=True)
    company = _clean_text(form.get("company_name"), "Company", 150, required=True)
    url = _clean_text(form.get("application_url"), "Application URL", 500, required=True)
    if not is_safe_application_url(url):
        raise TrackerValidationError("Enter a valid http or https application URL.")
    applied_date = parse_optional_date(form.get("applied_date"), "application date")
    if not applied_date:
        raise TrackerValidationError("Application date is required.")
    status = form.get("status", "Applied")
    if status not in PIPELINE_STATUSES:
        raise TrackerValidationError("Choose a valid application status.")
    interview_date = parse_optional_date(form.get("interview_date"), "interview date")
    notes = _clean_text(form.get("personal_notes"), "Notes", 5000)
    return title, company, url, applied_date, status, interview_date, notes


def validate_internal_tracker_update(form):
    status = form.get("tracker_status", "inherit")
    if status != "inherit" and status not in INTERNAL_SEEKER_STATUSES:
        raise TrackerValidationError("Job seekers may set Interview or Withdrawn; other outcomes are managed by the employer.")
    interview_date = parse_optional_date(form.get("interview_date"), "interview date")
    if status != "Interview":
        interview_date = None
    notes = _clean_text(form.get("personal_notes"), "Notes", 5000)
    return (None if status == "inherit" else status), interview_date, notes


def validate_external_tracker_update(form):
    status = form.get("status", "")
    if status not in PIPELINE_STATUSES:
        raise TrackerValidationError("Choose a valid application status.")
    applied_date = parse_optional_date(form.get("applied_date"), "application date")
    if not applied_date:
        raise TrackerValidationError("Application date is required.")
    interview_date = parse_optional_date(form.get("interview_date"), "interview date")
    if status != "Interview":
        interview_date = None
    notes = _clean_text(form.get("personal_notes"), "Notes", 5000)
    return status, applied_date, interview_date, notes


def _as_date(value):
    if isinstance(value, datetime):
        return value.date()
    return value if isinstance(value, date) else None


def internal_tracker_card(row, today=None):
    today = today or date.today()
    employer_status = row.get("employer_status") or "Pending"
    mapped = EMPLOYER_STATUS_MAP.get(employer_status, "Applied")
    seeker_status = row.get("tracker_status")
    # Employer decisions remain authoritative for final outcomes.
    status = mapped if employer_status in {"Selected", "Rejected"} else (seeker_status or mapped)
    card = dict(row)
    card.update({
        "tracker_key": f"internal-{row['id']}", "is_external": False,
        "status": status, "employer_status": employer_status,
    })
    applied = _as_date(row.get("applied_date"))
    interview = _as_date(row.get("interview_date"))
    card["follow_up_due"] = bool(applied and status in {"Applied", "Under Review"} and applied <= today - timedelta(days=7))
    card["interview_upcoming"] = bool(interview and today <= interview <= today + timedelta(days=14) and status == "Interview")
    return card


def external_tracker_card(row, today=None):
    today = today or date.today()
    card = dict(row)
    card.update({
        "tracker_key": f"external-{row['id']}", "is_external": True,
        "employer_status": None, "application_url_valid": is_safe_application_url(row.get("application_url")),
    })
    applied = _as_date(row.get("applied_date"))
    interview = _as_date(row.get("interview_date"))
    card["follow_up_due"] = bool(applied and card.get("status") in {"Applied", "Under Review"} and applied <= today - timedelta(days=7))
    card["interview_upcoming"] = bool(interview and today <= interview <= today + timedelta(days=14) and card.get("status") == "Interview")
    return card


def filter_tracker_cards(cards, title="", company="", status=""):
    title, company = title.casefold(), company.casefold()
    return [card for card in cards if
            (not title or title in str(card.get("job_title", "")).casefold()) and
            (not company or company in str(card.get("company_name", "")).casefold()) and
            (not status or card.get("status") == status)]


def tracker_statistics(cards):
    statuses = [card.get("status") for card in cards]
    return {
        "total": len(cards),
        "active": sum(status not in {"Offer", "Rejected", "Withdrawn"} for status in statuses),
        "interviews": statuses.count("Interview"),
        "offers": statuses.count("Offer"),
        "rejections": statuses.count("Rejected"),
    }
