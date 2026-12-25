"""Deterministic interview questions and answer-note validation."""

import hashlib
import json
import re

from ats_checker import SKILLS, calculate_ats_score


MAX_JOB_DESCRIPTION = 30000
MAX_ANSWER_LENGTH = 5000
CATEGORY_LABELS = (
    ("technical", "Technical questions"),
    ("projects", "Project questions"),
    ("experience", "Experience questions"),
    ("behavioral", "Behavioral questions"),
    ("skill_gaps", "Skill gap questions"),
)


def _has_phrase(text, phrase):
    return re.search(r"(?<![a-z0-9])" + re.escape(phrase.casefold()) + r"(?![a-z0-9])", (text or "").casefold()) is not None


def _resume_text(resume):
    parts = [resume.get("summary", ""), *(resume.get("skills", []) or [])]
    for section in ("education", "experience", "projects"):
        for entry in resume.get(section, []) or []:
            parts.extend(str(value) for value in entry.values() if value)
    return "\n".join(str(part) for part in parts if part)


def job_description_hash(job_description):
    return hashlib.sha256(job_description.strip().encode("utf-8")).hexdigest()


def _question(category, prompt, framework, source, ordinal):
    raw_id = f"{category}|{prompt}|{source}|{ordinal}".encode("utf-8")
    return {
        "id": "q_" + hashlib.sha256(raw_id).hexdigest()[:16],
        "category": category,
        "question": prompt,
        "framework": framework,
        "source": source,
    }


def generate_questions(resume, job_description):
    """Build job-specific questions using only JD and saved resume evidence."""
    description = (job_description or "").strip()
    if not description:
        raise ValueError("Paste a target job description before preparing questions.")
    if len(description) > MAX_JOB_DESCRIPTION:
        raise ValueError(f"Job descriptions must be {MAX_JOB_DESCRIPTION:,} characters or fewer.")

    analysis = calculate_ats_score(_resume_text(resume), description)
    groups = {"technical": [], "projects": [], "experience": [], "behavioral": [], "skill_gaps": []}
    jd_skills = [skill for skill in SKILLS if _has_phrase(description, skill)]
    for index, skill in enumerate(jd_skills[:8]):
        groups["technical"].append(_question(
            "technical", f"How would you apply {skill} to a problem described in this role?",
            "Outline the core concept, explain an approach and trade-offs, describe how you would validate it, then connect it to a real example only if you have one. State what you would need to learn if you have not used it.",
            f"Job description skill: {skill}", index,
        ))

    projects = resume.get("projects", []) or []
    for index, project in enumerate(projects[:8]):
        name = (project.get("name") or "Untitled project").strip()
        details = (project.get("details") or "").strip()
        framework = (
            "Briefly explain the project purpose, your contribution, one decision or challenge, and its outcome. Use accurate facts; fill in details that are not in the resume truthfully."
            if details else "Your resume lists this project without a description. Add its purpose, your contribution, and outcome only if you can state them truthfully."
        )
        groups["projects"].append(_question(
            "projects", f"Walk me through {name}. What did you contribute and what did you learn?",
            framework, f"Saved project: {name}" + (f" — {details[:240]}{'…' if len(details) > 240 else ''}" if details else " — no description saved"), index,
        ))

    experiences = resume.get("experience", []) or []
    for index, experience in enumerate(experiences[:8]):
        title = (experience.get("title") or "this role").strip()
        company = (experience.get("company") or "").strip()
        label = " at ".join(part for part in (title, company) if part)
        details = (experience.get("details") or "").strip()
        framework = (
            "Describe your responsibility, a specific action you personally took, and the outcome. Keep every claim accurate and add missing details manually and truthfully."
            if details else "Your resume has no responsibility details for this entry. Prepare a truthful example of your responsibilities and outcome, or add those details to the resume first."
        )
        groups["experience"].append(_question(
            "experience", f"What were your responsibilities and most useful lessons in {label}?",
            framework, f"Saved experience: {label}" + (f" — {details[:240]}{'…' if len(details) > 240 else ''}" if details else " — no description saved"), index,
        ))

    behaviorals = (
        "Tell me about a time you worked with others to resolve a difficult problem.",
        "Describe a time you had to learn a new tool or process to complete a task.",
        "Tell me about a time you balanced competing priorities or a changing requirement.",
    )
    for index, prompt in enumerate(behaviorals):
        groups["behavioral"].append(_question(
            "behavioral", prompt,
            "Use STAR: Situation (brief context), Task (your responsibility), Action (what you personally did), Result (the truthful outcome). If your resume does not contain an example, choose a real one yourself; do not invent details or metrics.",
            "Behavioral practice framework", index,
        ))

    present = [skill for skill in analysis["required_skills"] if skill in analysis["skills_detected"]]
    for index, skill in enumerate([skill for skill in analysis["required_skills"] if skill not in present][:8]):
        groups["skill_gaps"].append(_question(
            "skill_gaps", f"The job description asks for {skill}, which was not detected in your saved resume. What is your honest experience with it?",
            f"If you have used {skill}, describe a real example and your contribution. If you have not, say so directly and explain how you would learn or evaluate it. Do not claim experience that is not yours.",
            f"Requested skill not detected: {skill}", index,
        ))
    return groups


def initial_practice_data(groups):
    questions = [question for category in groups.values() for question in category]
    return {"questions": questions, "answers": {question["id"]: {"text": "", "practiced": False} for question in questions}}


def grouped_questions(practice_data):
    return {
        key: [question for question in practice_data["questions"] if question["category"] == key]
        for key, _label in CATEGORY_LABELS
    }


def decode_practice_data(value):
    if isinstance(value, (str, bytes, bytearray)):
        value = json.loads(value)
    if not isinstance(value, dict) or not isinstance(value.get("questions"), list) or not isinstance(value.get("answers"), dict):
        raise ValueError("Saved interview preparation data is invalid.")
    questions = [question for question in value["questions"] if isinstance(question, dict) and question.get("id") and question.get("category")]
    valid_ids = {question["id"] for question in questions}
    answers = {qid: answer for qid, answer in value["answers"].items() if qid in valid_ids and isinstance(answer, dict)}
    for qid in valid_ids:
        answers.setdefault(qid, {"text": "", "practiced": False})
    return {"questions": questions, "answers": answers}


def merge_practice_data(old_value, groups):
    """Refresh questions and retain answers/practice flags for stable IDs."""
    new_data = initial_practice_data(groups)
    try:
        old_data = decode_practice_data(old_value)
    except (TypeError, ValueError):
        return new_data
    for question in new_data["questions"]:
        qid = question["id"]
        if qid in old_data["answers"]:
            new_data["answers"][qid] = old_data["answers"][qid]
    return new_data


def save_practice_answers(practice_data, form):
    """Validate and apply only known answer and practiced fields."""
    data = decode_practice_data(practice_data)
    practiced_ids = set(form.getlist("practiced"))
    valid_ids = {question["id"] for question in data["questions"]}
    answers = {}
    for qid in valid_ids:
        current = data["answers"].get(qid, {})
        text = form.get(f"answer_{qid}", current.get("text", "")) or ""
        text = "".join(char for char in str(text) if char in "\n\r\t" or ord(char) >= 32).strip()
        if len(text) > MAX_ANSWER_LENGTH:
            raise ValueError(f"Answers must be {MAX_ANSWER_LENGTH:,} characters or fewer.")
        answers[qid] = {"text": text, "practiced": qid in practiced_ids}
    data["answers"] = answers
    return data
