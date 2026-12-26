import re

from fastapi import HTTPException

from app.core.config import settings
from app.graphs.supervisor import run_workflow
from app.modules.dashboard.service import record
from app.modules.resume.models import ResumeAnalysis
from app.modules.resume.schemas import AnalysisResponse, StoredAnalysis

from .redaction import EMAIL, PHONE, redact
from .scoring import compute_ats_score, score_resume


def _determine_analysis_mode(job_title, job_description):
    if job_description:
        return "full" if job_title else "job_description"
    return "job_title_only" if job_title else "general"


def view(row):
    return StoredAnalysis(
        **row.feedback,
        id=row.id,
        student_id=row.student_id,
        resume_score=row.resume_score,
        score_breakdown=row.score_breakdown,
        job_title=row.job_title,
        job_description=row.job_description,
        improved_content=row.improved_content,
        created_at=row.created_at,
        prompt_version=row.prompt_version,
        model=row.model,
    )


def load(db, student, analysis_id):
    row = db.query(ResumeAnalysis).filter_by(id=analysis_id, student_id=student).first()
    if not row:
        raise HTTPException(404, "Analysis not found.")
    return row


def analyze_resume(db, student, resume_text, job_title=None, job_description=None):
    # Compute presence on the original. Neither raw text nor contact matches enter graph state.
    ats, observations = compute_ats_score(resume_text)
    contacts = bool(EMAIL.search(resume_text)) + bool(PHONE.search(resume_text))
    text = redact(resume_text)[: settings.MAX_TEXT_CHARS_FOR_PROMPT]
    title = redact((job_title or "").strip())[:255] or None
    description = redact((job_description or "").strip()) or None
    data = dict(
        resume_text=text,
        job_title=title,
        job_description=description,
        analysis_mode=_determine_analysis_mode(title, description),
        ats_score=ats,
        ats_observations=observations,
        job_match_score=None,
        job_match_analysis=None,
    )
    db.rollback()
    result = run_workflow("resume_analyze", student, data)
    response = AnalysisResponse.model_validate(result["final_response"])
    section_scores = {s.section_name: s.score for s in response.section_analysis if s.is_present}
    score, breakdown = score_resume(text, contacts, section_scores, description)
    response.overall_score = score
    improved = result.get("improved_text") or ""
    # Accept only an extractive rewrite. Fall back to cleaned source lines for unsupported claims.
    lines = {line.strip(" -*\t") for line in text.splitlines()}
    if not improved.strip() or any(
        line.strip(" -*\t") not in lines for line in improved.splitlines() if line.strip()
    ):
        improved = "\n".join(
            re.sub(r"[ \t]+", " ", line.strip()) for line in text.splitlines() if line.strip()
        )
    row = ResumeAnalysis(
        student_id=student,
        job_title=title,
        job_description=description,
        extracted_text=text,
        sections=[s.model_dump() for s in response.section_analysis],
        section_scores=section_scores,
        deterministic_checks=observations,
        resume_score=score,
        score_breakdown=breakdown,
        feedback=response.model_dump(mode="json"),
        improved_content={"text": improved},
        prompt_version=settings.PROMPT_VERSION,
        model=result["model"],
    )
    db.add(row)
    record(db, student, "resume_analyzed", row, snapshot=True)
    return view(row)
