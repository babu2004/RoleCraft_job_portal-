"""Deterministic job matching from seeker profile/resume and available listings."""

import re
from urllib.parse import urlsplit

from ats_checker import SKILLS


SKILL_ALIASES = {
    "py": "python", "python 3": "python", "python3": "python",
    "js": "javascript", "java script": "javascript", "ecmascript": "javascript",
    "ts": "typescript", "nodejs": "node.js", "node js": "node.js",
    "react.js": "react", "reactjs": "react", "vue.js": "vue", "vuejs": "vue",
    "postgres": "postgresql", "postgre sql": "postgresql", "mariadb": "mysql",
    "k8s": "kubernetes", "amazon web services": "aws", "amazon aws": "aws",
    "google cloud platform": "google cloud", "gcp": "google cloud",
    "azure cloud": "azure", "restful api": "rest api", "restful apis": "rest api",
    "rest apis": "rest api", "html5": "html", "css3": "css",
    "power bi": "power bi", "ms excel": "excel", "microsoft excel": "excel",
    "project mgmt": "project management", "c sharp": "c#", "c-sharp": "c#",
}

STOP_WORDS = set("""a an and are as at be been by for from has have in into is it its of on or our the their this to with will you your we can may should must about across after all also any based both build built company developing development experience years year role team work working using including required preferred""".split())
TOKEN_RE = re.compile(r"[a-z0-9+#.]+", re.I)


def normalize_skill(value):
    text = re.sub(r"\s+", " ", str(value or "").strip().casefold())
    text = text.strip(" ,;|/\t\r\n")
    return SKILL_ALIASES.get(text, text)


def _skill_terms(value):
    if isinstance(value, (list, tuple, set)):
        pieces = value
    else:
        pieces = re.split(r"[,;|\n]+", str(value or ""))
    return {normalize_skill(piece) for piece in pieces if normalize_skill(piece)}


def _resume_text(profile, resume):
    parts = [
        profile.get("education", "") or "", profile.get("experience", "") or "",
        profile.get("skills", "") or "", resume.get("summary", "") or "",
    ]
    parts.extend(resume.get("skills", []) or [])
    for section in ("education", "experience", "projects"):
        for entry in resume.get(section, []) or []:
            parts.extend(str(value) for value in entry.values() if value)
    return " ".join(str(part) for part in parts if part)


def _tokens(text):
    return {token.casefold() for token in TOKEN_RE.findall(str(text or "")) if len(token) > 2 and token.casefold() not in STOP_WORDS}


def _extract_known_skills(text):
    found = set()
    lowered = str(text or "").casefold()
    for skill in SKILLS:
        if re.search(r"(?<![a-z0-9])" + re.escape(skill.casefold()) + r"(?![a-z0-9])", lowered):
            found.add(normalize_skill(skill))
    for alias, canonical in SKILL_ALIASES.items():
        if re.search(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])", lowered):
            found.add(canonical)
    return found


def _trusted_external_url(job):
    source_hosts = {"Jobicy": "jobicy.com", "Remote OK": "remoteok.com"}
    host_expected = source_hosts.get(job.get("source"))
    if not host_expected:
        return False
    try:
        parsed = urlsplit(str(job.get("original_url") or ""))
        host = (parsed.hostname or "").lower()
        port = parsed.port
        return (
            parsed.scheme in {"http", "https"}
            and (host == host_expected or host.endswith("." + host_expected))
            and parsed.username is None and parsed.password is None
            and (port is None or (parsed.scheme == "https" and port == 443) or (parsed.scheme == "http" and port == 80))
        )
    except ValueError:
        return False


def _job_skills(job, job_text):
    declared = _skill_terms(job.get("required_skills"))
    declared |= _skill_terms(job.get("skills"))
    declared |= _extract_known_skills(job_text)
    return {skill for skill in declared if skill}


def _candidate_skills(profile, resume, resume_text):
    skills = _skill_terms(profile.get("skills"))
    skills |= _skill_terms(resume.get("skills", []))
    skills |= _extract_known_skills(resume_text)
    return {skill for skill in skills if skill}


def recommend_jobs(profile, resume, jobs, limit=100):
    """Return jobs sorted by a transparent 65% skills / 35% text score.

    Skill score is coverage of normalized job skills by profile/resume skills.
    Text score is coverage of meaningful job title, description, skills, and
    qualification terms by profile/resume text. When a listing has no
    recognizable skills, the text score supplies the full score.
    """
    profile = profile or {}
    resume = resume or {}
    candidate_text = _resume_text(profile, resume)
    candidate_tokens = _tokens(candidate_text)
    candidate_skills = _candidate_skills(profile, resume, candidate_text)
    ranked = []
    for job in jobs or []:
        if not job.get("job_title") or (job.get("is_external") and not _trusted_external_url(job)):
            continue
        if job.get("is_external") and not job.get("is_active", 1):
            continue
        job_text = " ".join(str(job.get(field) or "") for field in (
            "job_title", "job_description", "required_skills", "qualification",
        ))
        job_skills = _job_skills(job, job_text)
        matched = sorted(job_skills & candidate_skills)
        missing = sorted(job_skills - candidate_skills)
        skills_score = (100 * len(matched) / len(job_skills)) if job_skills else None
        job_tokens = _tokens(job_text)
        text_score = 100 * len(job_tokens & candidate_tokens) / len(job_tokens) if job_tokens else 0
        score = round(.65 * skills_score + .35 * text_score) if skills_score is not None else round(text_score)
        reasons = []
        if job_skills:
            reasons.append(f"Matched {len(matched)} of {len(job_skills)} recognized job skills.")
            if matched:
                reasons.append("Relevant skills found: " + ", ".join(matched) + ".")
            if missing:
                reasons.append("Skills not found in your profile or resume: " + ", ".join(missing) + ".")
        else:
            reasons.append("No recognized required skills were available; the score uses resume/profile text overlap.")
        reasons.append(f"Relevant wording overlaps with {len(job_tokens & candidate_tokens)} of {len(job_tokens)} meaningful job terms.")
        item = dict(job)
        item.update({
            "match_score": max(0, min(100, score)),
            "matched_skills": matched,
            "missing_skills": missing,
            "skill_score": round(skills_score) if skills_score is not None else None,
            "text_score": round(text_score),
            "match_reasons": reasons,
        })
        ranked.append(item)
    ranked.sort(key=lambda item: (-item["match_score"], str(item.get("posted_date") or "")))
    return ranked[:limit]
