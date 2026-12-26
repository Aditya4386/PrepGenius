import re

from fastapi import HTTPException

from app.core.config import settings
from app.graphs.supervisor import run_workflow
from app.modules.dashboard.service import record
from app.modules.resume.models import ResumeBuilderSession as Session
from app.modules.resume.schemas import ResumeBuilderAnswerResponse, ResumeBuilderSessionResponse

from .state import SECTIONS


def load(db, student, session_id=None):
    query = db.query(Session).filter_by(student_id=student)
    if session_id:
        query = query.filter_by(id=session_id)
    else:
        query = query.filter_by(status="in_progress").order_by(Session.updated_at.desc())
    row = query.first()
    if not row:
        raise HTTPException(404, "Session not found.")
    return row


def view(row):
    return ResumeBuilderSessionResponse.model_validate(row).model_copy(
        update={
            "question": row.progress.get("question"),
            "assembled_resume": row.progress.get("assembled_resume"),
            "keyword_coverage": row.progress.get("keyword_coverage"),
        }
    )


def start(db, student, data):
    db.rollback()
    result = run_workflow("resume_builder_turn", student, data.model_dump())
    progress = dict(result["progress"], model=result["model"], prompt_version=settings.PROMPT_VERSION)
    row = Session(
        student_id=student, **data.model_dump(), current_section=SECTIONS[0], progress=progress
    )
    db.add(row)
    record(db, student, "builder_started", row)
    return view(row)


def check(row, section):
    if row.status != "in_progress" or row.current_section != section:
        raise HTTPException(400, "This is not the current section.")


def answer(db, student, session_id, request):
    row = load(db, student, session_id)
    check(row, request.section)
    if any(d["section"] == request.section for d in row.drafts):
        raise HTTPException(409, "Review and approve the existing draft first.")
    answers = [*row.answers, request.model_dump()]
    data = dict(
        job_title=row.job_title,
        section=request.section,
        progress=row.progress,
        prior=[a["content"] for a in row.approved_sections if a["section"] != "contact"],
        answers=[a["answer"] for a in answers if a["section"] == request.section],
    )
    db.expunge(row)
    db.rollback()
    result = run_workflow("resume_builder_turn", student, data)
    row.progress = dict(result["progress"], model=result["model"] or row.progress.get("model"))
    row.answers = answers
    response = ResumeBuilderAnswerResponse(
        section=request.section,
        draft=result.get("draft", ""),
        needs_followup=bool(result.get("followup_question")),
        followup_question=result.get("followup_question"),
    )
    if not response.needs_followup:
        row.drafts = [*row.drafts, {"section": request.section, "draft": response.draft}]
    db.add(row)
    record(db, student, "builder_answered", row)
    return response


def approve(db, student, session_id, section, content):
    row = load(db, student, session_id)
    check(row, section)
    if not any(d["section"] == section for d in row.drafts):
        raise HTTPException(409, "Complete the section questions before approval.")
    approved = [*row.approved_sections, dict(section=section, content=content)]
    row.approved_sections = approved
    progress = dict(row.progress)
    progress["question"] = progress.pop("next_question", None)
    row.current_section = SECTIONS[len(approved)] if len(approved) < len(SECTIONS) else None
    if not row.current_section:
        row.status = "completed"
        text = "\n\n".join(a["section"].upper() + "\n" + a["content"] for a in approved)
        progress["assembled_resume"] = text
        keywords = progress["keywords"]
        body = "\n".join(a["content"] for a in approved if a["section"] != "contact")
        covered = [k for k in keywords if re.search(r"(?<!\w)" + re.escape(k) + r"(?!\w)", body, re.I)]
        progress["keyword_coverage"] = dict(
            covered_keywords=covered,
            missing_keywords=[k for k in keywords if k not in covered],
            coverage_percentage=round(len(covered) * 100 / len(keywords), 2) if keywords else None,
        )
    row.progress = progress
    record(db, student, "builder_approved", row)
    return {"section": section, "next_section": row.current_section, "status": row.status, **progress}


def export(row):
    if row.status != "completed":
        raise HTTPException(400, "Resume is not yet completed.")
    return row.progress["assembled_resume"]
