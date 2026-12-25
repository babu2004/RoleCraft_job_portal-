"""Small, deterministic ATS-style resume matching helpers."""

import re


class ResumeTextError(ValueError):
    """Raised when a PDF cannot provide usable text for scoring."""


SKILLS = (
    "python", "java", "javascript", "typescript", "c++", "c#", "sql", "mysql",
    "postgresql", "flask", "django", "react", "node.js", "rest api", "aws",
    "azure", "google cloud", "docker", "kubernetes", "git", "linux", "html",
    "css", "excel", "machine learning", "data analysis", "project management",
    "communication", "agile", "scrum", "testing", "leadership",
)

STOP_WORDS = set("""a an and are as at be by for from has have in is it of on or our that the their this to with will you your we can may should must about into using working within across including strong experience year years role team""".split())
TOKEN_RE = re.compile(r"[a-z0-9+#.]+", re.I)


def extract_resume_text(stream):
    """Extract selectable text from an uploaded PDF stream without saving it."""
    try:
        from pypdf import PdfReader

        stream.seek(0)
        reader = PdfReader(stream, strict=False)
        if reader.is_encrypted:
            try:
                if not reader.decrypt(""):
                    raise ResumeTextError("The PDF is encrypted and cannot be read.")
            except Exception as exc:
                raise ResumeTextError("The PDF is encrypted and cannot be read.") from exc
        text = "\n".join(page.extract_text() or "" for page in reader.pages).strip()
    except ResumeTextError:
        raise
    except Exception as exc:
        raise ResumeTextError("The PDF could not be read. Please upload a valid, text-based PDF.") from exc
    if not text:
        raise ResumeTextError("No selectable text was found in the PDF.")
    return text


def _tokens(text):
    return {token.lower() for token in TOKEN_RE.findall(text) if token.lower() not in STOP_WORDS and len(token) > 1}


def _contains(text, phrase):
    return re.search(r"(?<![a-z0-9])" + re.escape(phrase.lower()) + r"(?![a-z0-9])", text.lower()) is not None


def calculate_ats_score(resume_text, job_description):
    """Score resume/JD overlap with 50% keywords, 30% skills, 20% token overlap.

    If the description has no recognized skills, the remaining two components
    are proportionally rescaled. Keyword lists are limited to the 12 most
    frequent meaningful JD tokens to keep feedback concise and explainable.
    """
    resume_text = resume_text or ""
    job_description = (job_description or "").strip()
    if not job_description:
        raise ValueError("Please enter a job description.")

    jd_tokens = _tokens(job_description)
    resume_tokens = _tokens(resume_text)
    frequencies = {}
    for token in TOKEN_RE.findall(job_description.lower()):
        if token in jd_tokens:
            frequencies[token] = frequencies.get(token, 0) + 1
    keywords = [token for token, _ in sorted(frequencies.items(), key=lambda item: (-item[1], item[0]))[:12]]
    if not keywords:
        raise ValueError("The job description does not contain enough readable keywords to score.")

    matched_keywords = [word for word in keywords if word in resume_tokens]
    missing_keywords = [word for word in keywords if word not in resume_tokens]
    jd_skills = [skill for skill in SKILLS if _contains(job_description, skill)]
    skills_detected = [skill for skill in SKILLS if _contains(resume_text, skill)]
    matched_skills = [skill for skill in jd_skills if skill in skills_detected]
    keyword_coverage = 100 * len(matched_keywords) / len(keywords)
    jd_overlap = 100 * len(jd_tokens & resume_tokens) / len(jd_tokens) if jd_tokens else 0
    skills_match = 100 * len(matched_skills) / len(jd_skills) if jd_skills else None
    if jd_skills:
        score = .5 * keyword_coverage + .3 * skills_match + .2 * jd_overlap
    else:
        score = (.5 * keyword_coverage + .2 * jd_overlap) / .7

    suggestions = []
    if missing_keywords:
        suggestions.append("Add relevant missing terms where they accurately describe your experience: " + ", ".join(missing_keywords[:6]) + ".")
    if jd_skills and len(matched_skills) < len(jd_skills):
        absent = [skill for skill in jd_skills if skill not in skills_detected]
        suggestions.append("If applicable, make your experience with these requested skills clearer: " + ", ".join(absent[:6]) + ".")
    if not re.search(r"\b(experience|projects?|education|skills)\b", resume_text, re.I):
        suggestions.append("Use clear sections such as Skills, Experience, Projects, and Education.")
    suggestions.append("Use specific, truthful examples and measurable outcomes; this score is an estimate, not a prediction of selection.")

    return {
        "score": max(0, min(100, round(score))),
        "matched_keywords": matched_keywords,
        "missing_keywords": missing_keywords,
        "skills_detected": skills_detected,
        "matched_skills": matched_skills,
        "required_skills": jd_skills,
        "keyword_coverage": round(keyword_coverage),
        "skills_match": round(skills_match) if skills_match is not None else None,
        "jd_overlap": round(jd_overlap),
        "suggestions": suggestions,
    }
