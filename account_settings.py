"""Validation and profile-completion helpers for account settings."""

import re


class AccountSettingsError(ValueError):
    """Raised when account settings input is invalid."""


def clean_account_text(value, label, maximum, required=False):
    cleaned = "".join(char for char in str(value or "") if char in "\n\r\t" or ord(char) >= 32).strip()
    if required and not cleaned:
        raise AccountSettingsError(f"{label} is required.")
    if len(cleaned) > maximum:
        raise AccountSettingsError(f"{label} must be {maximum} characters or fewer.")
    return cleaned


def validate_account_details(name, email):
    name = clean_account_text(name, "Name", 100, required=True)
    email = clean_account_text(email, "Email address", 150, required=True).lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise AccountSettingsError("Enter a valid email address.")
    return name, email


def validate_new_password(current_password, new_password, confirm_password):
    current_password = str(current_password or "")
    new_password = str(new_password or "")
    confirm_password = str(confirm_password or "")
    if not current_password:
        raise AccountSettingsError("Enter your current password to change it.")
    if len(new_password) < 6:
        raise AccountSettingsError("New password must be at least 6 characters long.")
    if new_password != confirm_password:
        raise AccountSettingsError("New password and confirmation do not match.")
    return current_password, new_password


def _present(value):
    if isinstance(value, (list, tuple, dict)):
        return bool(value)
    return bool(str(value or "").strip())


def seeker_profile_completion(user, profile, resume_data=None, resume_exists=False):
    profile = profile or {}
    resume_data = resume_data or {}
    resume_data = resume_data if isinstance(resume_data, dict) else {}
    fields = [
        ("Name", user.get("name")),
        ("Contact information", profile.get("phone") or user.get("email")),
        ("Education", profile.get("education") or resume_data.get("education")),
        ("Skills", profile.get("skills") or resume_data.get("skills")),
        ("Resume", profile.get("resume_path") or resume_exists),
        ("Experience or projects", profile.get("experience") or resume_data.get("experience") or resume_data.get("projects")),
    ]
    missing = [label for label, value in fields if not _present(value)]
    return int(round(100 * (len(fields) - len(missing)) / len(fields))), missing


def employer_profile_completion(user, company):
    company = company or {}
    criteria = [
        ("Company name", company.get("company_name")),
        ("Contact information", user.get("email")),
        ("Company description", company.get("description")),
        ("Website or company details", company.get("website") or (company.get("industry") and company.get("location"))),
    ]
    missing = [label for label, value in criteria if not _present(value)]
    return int(round(100 * (len(criteria) - len(missing)) / len(criteria))), missing
