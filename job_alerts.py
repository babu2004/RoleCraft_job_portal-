"""Saved job-search validation and idempotent scheduled alert processing."""

import re
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from database import execute_db, query_db
from external_jobs import cached_external_jobs, sync_external_jobs_if_due
from job_recommendations import recommend_jobs


ALERT_FREQUENCIES = ("daily", "weekly")
JOB_TYPES = ("Full Time", "Part Time", "Internship", "Contract", "Remote")


class SavedSearchValidationError(ValueError):
    """Raised when a saved-search form is invalid."""


def is_safe_alert_url(source, url):
    expected = {"Jobicy": "jobicy.com", "Remote OK": "remoteok.com"}.get(source)
    if not expected:
        return False
    try:
        parsed = urlsplit(str(url or ""))
        host = (parsed.hostname or "").lower()
        port = parsed.port
        return bool(
            parsed.scheme in {"http", "https"}
            and (host == expected or host.endswith("." + expected))
            and parsed.username is None and parsed.password is None
            and not any(char.isspace() for char in str(url or ""))
            and (port is None or (parsed.scheme == "https" and port == 443) or (parsed.scheme == "http" and port == 80))
        )
    except ValueError:
        return False


def validate_saved_search_form(form):
    def clean(field, label, maximum):
        value = "".join(char for char in str(form.get(field) or "") if char in "\n\r\t" or ord(char) >= 32).strip()
        if len(value) > maximum:
            raise SavedSearchValidationError(f"{label} must be {maximum} characters or fewer.")
        return value

    name = clean("name", "Search name", 100)
    keywords = clean("keywords", "Keywords", 255)
    location = clean("location", "Location", 150)
    skills = clean("skills", "Skills", 500)
    experience = clean("experience_level", "Experience level", 100)
    job_type = form.get("job_type", "")
    frequency = form.get("frequency", "daily")
    if not name:
        raise SavedSearchValidationError("Search name is required.")
    if job_type and job_type not in JOB_TYPES:
        raise SavedSearchValidationError("Choose a supported job type.")
    if frequency not in ALERT_FREQUENCIES:
        raise SavedSearchValidationError("Choose daily or weekly alerts.")
    if not any((keywords, location, job_type, skills, experience)):
        raise SavedSearchValidationError("Add at least one search criterion.")
    return {
        "name": name, "keywords": keywords, "location": location,
        "job_type": job_type or None, "skills": skills,
        "experience_level": experience, "frequency": frequency,
    }


def _keyword_phrases(value):
    return [part.strip().casefold() for part in re.split(r"[,;\n]+", value or "") if part.strip()]


def _job_text(job):
    return " ".join(str(job.get(field) or "") for field in (
        "job_title", "job_description", "required_skills", "qualification", "company_name",
    )).casefold()


def match_saved_search(search, job):
    """Match one valid active job and return score/explanation, or None."""
    if job.get("is_external") and not job.get("is_active", 1):
        return None
    text = _job_text(job)
    phrases = _keyword_phrases(search.get("keywords"))
    matched_keywords = [phrase for phrase in phrases if phrase in text]
    if phrases and not matched_keywords:
        return None

    location = (search.get("location") or "").strip().casefold()
    job_location = " ".join(str(job.get(field) or "") for field in ("location", "remote_details")).casefold()
    if location and location not in job_location:
        return None
    requested_type = (search.get("job_type") or "").strip().casefold()
    if requested_type and requested_type != str(job.get("employment_type") or "").casefold():
        return None
    experience = (search.get("experience_level") or "").strip().casefold()
    qualification = str(job.get("qualification") or "").casefold()
    if experience and qualification and experience not in qualification:
        return None

    wanted_skills = [skill.strip() for skill in re.split(r"[,;|\n]+", search.get("skills") or "") if skill.strip()]
    candidate_profile = {"skills": ", ".join(wanted_skills), "experience": search.get("experience_level") or ""}
    candidate_resume = {"summary": " ".join(phrases), "skills": wanted_skills}
    ranked = recommend_jobs(candidate_profile, candidate_resume, [job], limit=1)
    if not ranked:
        return None
    scored = ranked[0]
    matched_skills = scored["matched_skills"]
    if wanted_skills and not matched_skills:
        return None

    has_semantic_terms = bool(phrases or wanted_skills or experience)
    score = scored["match_score"] if wanted_skills else scored["text_score"]
    if not has_semantic_terms:
        # A location/type-only search matches when its explicit filters match.
        score = 100
    reasons = []
    if matched_keywords:
        reasons.append("Keyword matches: " + ", ".join(matched_keywords) + ".")
    if matched_skills:
        reasons.append("Skill matches: " + ", ".join(matched_skills) + ".")
    if wanted_skills:
        missing = scored["missing_skills"]
        if missing:
            reasons.append("Requested skills not listed: " + ", ".join(missing) + ".")
    if location:
        reasons.append(f"Location matches {search['location']}.")
    if requested_type:
        reasons.append(f"Job type matches {search['job_type']}.")
    if experience and qualification:
        reasons.append(f"Qualification matches {search['experience_level']}.")
    if not reasons:
        reasons.append("The job matches your selected location and job-type criteria.")
    return {
        "score": max(0, min(100, int(score))),
        "matched_keywords": matched_keywords,
        "matched_skills": matched_skills,
        "missing_skills": scored["missing_skills"] if wanted_skills else [],
        "reasons": reasons,
    }


def _due(search, now):
    last = search.get("last_processed_at")
    if not last:
        return True
    interval = timedelta(days=1 if search.get("frequency") == "daily" else 7)
    return last <= now - interval


def _recent(job, cutoff, is_external):
    added = job.get("created_at") if is_external else job.get("posted_date")
    return bool(added and added >= cutoff)


def process_due_job_alerts(now=None):
    """Process due saved searches; safe to rerun and suitable for Task Scheduler."""
    now = now or datetime.utcnow().replace(microsecond=0)
    sync_external_jobs_if_due()
    searches = query_db(
        """SELECT s.* FROM saved_job_searches s
           LEFT JOIN user_notification_preferences p ON p.user_id = s.user_id
           WHERE s.is_active = 1 AND COALESCE(p.job_alerts_enabled, 1) = 1;""", (),
    ) or []
    internal_jobs = query_db(
        """SELECT j.id, j.job_title, j.job_description, j.required_skills, j.location,
                  j.salary, j.qualification, j.employment_type, j.posted_date,
                  c.company_name, 0 AS is_external
           FROM jobs j JOIN companies c ON c.id = j.company_id
           WHERE j.is_active = 1
             AND (j.expires_at IS NULL OR j.expires_at > CURRENT_TIMESTAMP);""", (),
    ) or []
    external_jobs = cached_external_jobs() or []
    processed = 0
    matches = 0
    created = 0

    for search in searches:
        if not _due(search, now):
            continue
        cutoff = search.get("last_processed_at") or search.get("updated_at") or search.get("created_at")
        if not cutoff:
            cutoff = now - timedelta(days=1 if search.get("frequency") == "daily" else 7)
        for is_external, candidates in ((False, internal_jobs), (True, external_jobs)):
            for job in candidates:
                if not _recent(job, cutoff, is_external):
                    continue
                result = match_saved_search(search, job)
                if result is None:
                    continue
                matches += 1
                source = job.get("source") if is_external else "Portal"
                listing_key = f"external:{job['id']}" if is_external else f"internal:{job['id']}"
                external_id = job.get("id") if is_external else None
                internal_id = None if is_external else job.get("id")
                original_url = job.get("original_url") if is_external else None
                if is_external:
                    if not is_safe_alert_url(source, original_url):
                        continue
                terms = result["matched_keywords"] + result["matched_skills"]
                execute_db(
                    """INSERT INTO job_alert_notifications
                       (user_id, saved_search_id, listing_key, source, internal_job_id,
                        external_job_id, job_title, company_name, location, original_url,
                        match_score, matched_terms)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(saved_search_id, listing_key) DO NOTHING;""",
                    (search["user_id"], search["id"], listing_key, source, internal_id,
                     external_id, job.get("job_title", "")[:150], job.get("company_name", "")[:150],
                     job.get("location", "")[:255], original_url, result["score"], ", ".join(terms)[:1000]),
                )
                created += 1
        execute_db(
            "UPDATE saved_job_searches SET last_processed_at = ? WHERE id = ?;",
            (now, search["id"]),
        )
        processed += 1
    return {"searches_processed": processed, "matching_jobs": matches, "notifications_attempted": created}
