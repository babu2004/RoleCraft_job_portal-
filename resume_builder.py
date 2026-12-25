"""Resume builder data validation and profile-prefill helpers."""

import re


TEMPLATES = {"classic", "modern"}
ENTRY_FIELDS = {
    "education": ("school", "credential", "location", "dates", "details"),
    "experience": ("title", "company", "location", "dates", "details"),
    "projects": ("name", "technologies", "link", "details"),
}
FIELD_LIMITS = {
    "name": 100, "email": 150, "phone": 25, "location": 150,
    "website": 200, "summary": 3000, "skills": 2000,
    "school": 150, "credential": 150, "title": 150, "company": 150,
    "dates": 100, "details": 3000, "technologies": 300,
    "link": 300, "skill": 80,
}


class ResumeValidationError(ValueError):
    """Raised for resume form content that exceeds supported limits."""


def _clean(value, field):
    value = "".join(char for char in str(value or "") if char in "\n\r\t" or ord(char) >= 32).strip()
    limit = FIELD_LIMITS.get(field, 150)
    if len(value) > limit:
        raise ResumeValidationError(f"{field.replace('_', ' ').title()} must be {limit} characters or fewer.")
    return value


def profile_prefill(user, profile):
    profile = profile or {}
    education_text = (profile.get("education") or "").strip()
    education = [{"school": "", "credential": education_text, "location": "", "dates": "", "details": ""}] if education_text else []
    skills = [skill.strip() for skill in (profile.get("skills") or "").split(",") if skill.strip()]
    return {
        "contact": {
            "name": user.get("name", ""), "email": user.get("email", ""),
            "phone": profile.get("phone") or "", "location": "", "website": "",
        },
        "summary": (profile.get("experience") or "").strip(),
        "education": education,
        "experience": [],
        "projects": [],
        "skills": skills,
    }


def resume_form_draft(form, user, profile):
    """Keep safely autoescaped submitted values visible after validation errors."""
    data = profile_prefill(user, profile)
    data["contact"] = {key: form.get(key, "") for key in ("name", "email", "phone", "location", "website")}
    data["summary"] = form.get("summary", "")
    data["skills"] = [skill.strip() for raw in form.getlist("skills") for skill in raw.split(",") if skill.strip()]
    for section, fields in ENTRY_FIELDS.items():
        values = {field: form.getlist(f"{section}_{field}") for field in fields}
        count = min(20, max((len(items) for items in values.values()), default=0))
        data[section] = [
            {field: values[field][index] if index < len(values[field]) else "" for field in fields}
            for index in range(count)
        ]
    return data


def parse_resume_form(form):
    data = {
        "contact": {key: _clean(form.get(key), key) for key in ("name", "email", "phone", "location", "website")},
        "summary": _clean(form.get("summary"), "summary"),
        "skills": [], "education": [], "experience": [], "projects": [],
    }
    if not data["contact"]["name"]:
        raise ResumeValidationError("Name is required.")
    email = data["contact"]["email"]
    if email and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise ResumeValidationError("Enter a valid email address.")
    data["skills"] = [_clean(skill, "skill") for raw in form.getlist("skills") for skill in raw.split(",") if skill.strip()]
    if len(data["skills"]) > 50:
        raise ResumeValidationError("Add no more than 50 skills.")
    for section, fields in ENTRY_FIELDS.items():
        values = {field: form.getlist(f"{section}_{field}") for field in fields}
        count = max((len(items) for items in values.values()), default=0)
        if count > 20:
            raise ResumeValidationError(f"Add no more than 20 {section} entries.")
        for index in range(count):
            item = {field: _clean(values[field][index] if index < len(values[field]) else "", field) for field in fields}
            if any(item.values()):
                data[section].append(item)
    template = form.get("template", "classic")
    if template not in TEMPLATES:
        raise ResumeValidationError("Choose a supported resume template.")
    return data, template


def decode_resume(row):
    """Return stored JSON and template, accepting driver-decoded JSON values."""
    import json

    if not row:
        return None
    data = row.get("resume_data")
    if isinstance(data, (str, bytes, bytearray)):
        data = json.loads(data)
    if not isinstance(data, dict):
        raise ValueError("Stored resume data is invalid.")
    template = row.get("template", "classic")
    return data, template if template in TEMPLATES else "classic"
