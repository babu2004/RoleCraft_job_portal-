"""Deterministic job-specific resume recommendations grounded in saved text."""

import re
from copy import deepcopy

from ats_checker import calculate_ats_score


def _resume_text(data):
    values = [data.get("summary", "")]
    values.extend(data.get("skills", []))
    for section in ("education", "experience", "projects"):
        for entry in data.get(section, []) or []:
            values.extend(str(value) for value in entry.values() if value)
    return "\n".join(str(value) for value in values if value)


def _fragments(text):
    return [part.strip() for part in re.split(r"\s*(?:\n+|(?<=[.!?])\s+)\s*", text or "") if part.strip()]


def _has_term(text, term):
    return re.search(r"(?<![a-z0-9])" + re.escape(term.casefold()) + r"(?![a-z0-9])", (text or "").casefold()) is not None


def _relevant_existing_text(text, keywords):
    """Select original text fragments only; never compose new resume claims."""
    fragments = _fragments(text)
    relevant = [fragment for fragment in fragments if any(_has_term(fragment, keyword) for keyword in keywords)]
    return "\n".join(relevant or fragments)


def _section_keywords(text, analysis):
    all_terms = analysis["matched_keywords"] + analysis["matched_skills"]
    return [term for term in all_terms if _has_term(text, term)]


def _draft(identifier, section, label, original, suggested, reason, index=None, available=True):
    return {
        "id": identifier, "section": section, "label": label,
        "original": original or "", "suggested": suggested or "",
        "reason": reason, "index": index, "available": available,
    }


def optimize_resume(resume_data, job_description):
    """Reuse ATS scoring and produce editable drafts from existing resume text."""
    analysis = calculate_ats_score(_resume_text(resume_data), job_description)
    suggestions = []
    summary = resume_data.get("summary", "") or ""
    summary_terms = _section_keywords(summary, analysis)
    summary_draft = _relevant_existing_text(summary, summary_terms) if summary else ""
    summary_reason = (
        ("Relevant terms already present here: " + ", ".join(summary_terms) + ". Draft keeps the existing wording. ")
        if summary_terms else ("No matched job terms appear in the saved summary; the draft retains the original wording. " if summary else "No summary is saved. Add your own accurate background and focus manually. ")
    )
    suggestions.append(_draft("summary", "summary", "Professional summary", summary, summary_draft, summary_reason))

    skills = [str(skill) for skill in resume_data.get("skills", []) or []]
    required = [skill.casefold() for skill in analysis["required_skills"]]
    matched_first = [skill for skill in skills if any(_has_term(skill, term) for term in required)]
    skill_draft = ", ".join(matched_first + [skill for skill in skills if skill not in matched_first])
    skill_reason = (
        "Reorders only skills already saved in your resume; no skills were added."
        if matched_first else "No saved skill matched a recognized job skill. Add a skill only if you have it."
    )
    suggestions.append(_draft("skills", "skills", "Skills", ", ".join(skills), skill_draft, skill_reason))

    project_entries = resume_data.get("projects", []) or []
    if not project_entries:
        suggestions.append(_draft("projects_missing", "projects", "Project descriptions", "", "", "No projects are saved. Add project details manually in Resume Builder.", available=False))
    for index, entry in enumerate(project_entries):
        original = entry.get("details", "") or ""
        terms = _section_keywords(original, analysis)
        suggestion = _relevant_existing_text(original, terms) if original else ""
        reason = ("Relevant terms already present here: " + ", ".join(terms) + ". Draft uses those original sentences only.") if terms else ("No matched job terms appear in this saved description; the draft retains the original wording." if original else "No description is saved for this project. Add factual details manually.")
        suggestions.append(_draft(f"project_{index}", "projects", entry.get("name") or f"Project {index + 1}", original, suggestion, reason, index))

    experience_entries = resume_data.get("experience", []) or []
    if not experience_entries:
        suggestions.append(_draft("experience_missing", "experience", "Experience descriptions", "", "", "No work experience entries are saved. Add roles and details manually if applicable.", available=False))
    for index, entry in enumerate(experience_entries):
        original = entry.get("details", "") or ""
        terms = _section_keywords(original, analysis)
        suggestion = _relevant_existing_text(original, terms) if original else ""
        reason = ("Relevant terms already present here: " + ", ".join(terms) + ". Draft uses those original sentences only.") if terms else ("No matched job terms appear in this saved description; the draft retains the original wording." if original else "No description is saved for this role. Add factual responsibilities or outcomes manually.")
        suggestions.append(_draft(f"experience_{index}", "experience", entry.get("title") or f"Experience {index + 1}", original, suggestion, reason, index))

    missing_skills = [skill for skill in analysis["required_skills"] if skill not in analysis["skills_detected"]]
    project_details = [entry.get("details", "") or "" for entry in project_entries]
    experience_details = [entry.get("details", "") or "" for entry in experience_entries]
    relevant_project_terms = list(dict.fromkeys(term for text in project_details for term in _section_keywords(text, analysis)))
    relevant_experience_terms = list(dict.fromkeys(term for text in experience_details for term in _section_keywords(text, analysis)))
    recommendations = [
        {"section": "Professional summary", "text": summary_reason},
        {"section": "Skills", "text": ("If accurate, consider adding these requested skills manually: " + ", ".join(missing_skills) + ".") if missing_skills else "Your saved recognized skills align with the skills identified in this job description."},
        {"section": "Projects", "text": ("Saved project descriptions already mention " + ", ".join(relevant_project_terms) + "; bring those existing details forward.") if relevant_project_terms else ("No saved project description contains a matched job term. Review the source text and add accurate project context manually." if project_entries else "No projects are saved. Add project details manually if applicable.")},
        {"section": "Experience", "text": ("Saved experience descriptions already mention " + ", ".join(relevant_experience_terms) + "; bring those existing details forward.") if relevant_experience_terms else ("No saved experience description contains a matched job term. Review the source text and add accurate responsibilities or outcomes manually." if experience_entries else "No work experience entries are saved. Add role details manually if applicable.")},
    ]
    return {"analysis": analysis, "suggestions": suggestions, "recommendations": recommendations}


def apply_selected_suggestions(resume_data, suggestions, selected_ids, submitted_text):
    """Apply only selected, current suggestion drafts to a copy of saved data."""
    updated = deepcopy(resume_data)
    suggestion_map = {item["id"]: item for item in suggestions if item.get("available")}
    selected = set(selected_ids) & set(suggestion_map)
    for identifier in selected:
        item = suggestion_map[identifier]
        text = str(submitted_text.get(f"suggestion_{identifier}", item["suggested"]) or "")
        text = "".join(char for char in text if char in "\n\r\t" or ord(char) >= 32).strip()
        if len(text) > 3000:
            raise ValueError(f"{item['label']} must be 3000 characters or fewer.")
        if item["section"] == "summary":
            updated["summary"] = text
        elif item["section"] == "skills":
            if len(text) > 2000:
                raise ValueError("Skills must be 2,000 characters or fewer.")
            skills = [skill.strip() for skill in text.split(",") if skill.strip()]
            if len(skills) > 50 or any(len(skill) > 80 for skill in skills):
                raise ValueError("Skills must contain at most 50 items, each no longer than 80 characters.")
            updated["skills"] = skills
        elif item["section"] in ("projects", "experience"):
            updated[item["section"]][item["index"]]["details"] = text
    return updated, selected
