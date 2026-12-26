import logging
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy.orm import defer
from sqlalchemy.orm.exc import StaleDataError

from app.core.config import settings
from app.graphs.supervisor import run_workflow
from app.modules.dashboard.service import record
from app.modules.interview.models import Interview, InterviewTurn
from app.modules.profile.models import StudentProfile
from app.modules.roadmap.templates import role_template

from .schemas import Answer, Setup
from .speech import measure_speech


def load(db, student, session_id):
    row = db.query(Interview).filter_by(id=session_id, student_id=student).first()
    if not row:
        raise HTTPException(404, "Interview not found.")
    return row


def view(row, detail=True):
    data = dict(
        id=row.id,
        setup=row.setup,
        created_at=row.created_at.isoformat() + "Z",
        current=row.current,
        summary=row.summary,
    )
    data.update(status="completed" if row.summary else "in_progress", ended_at=row.ended_at)
    if detail and row.summary:
        data["turns"] = row.turns
    return data


def advance(db, row, *, speech_timing=None, **action):
    state = dict(setup=row.setup, current=row.current, turns=row.turns or [], **action)
    if row.id:
        db.expunge(row)
        db.rollback()  # Release the read transaction before calling the model.
    try:
        result = run_workflow("interview_turn" if row.id else "interview_start", row.student_id, state)
    except HTTPException:
        raise
    except Exception as error:
        logging.getLogger(__name__).warning("Interview generation failed (%s)", type(error).__name__)
        raise HTTPException(
            503, "Interview AI unavailable. Check the model configuration or retry."
        ) from error
    if result.get("repeat"):
        raise HTTPException(422, "Please rephrase your answer and try again.")
    row.current = result["current"]
    row.turns = result["turns"]
    if speech_timing is not None:
        row.turns[-1]["speech_metrics"] = measure_speech(speech_timing, action["answer"])
    row.summary = result.get("summary")
    if row.summary:
        row.ended_at = datetime.now(timezone.utc)
    row.prompt_version = settings.PROMPT_VERSION
    row.model = result["model"] or row.model
    db.add(row)
    try:
        if action.get("answer"):
            last = row.turns[-1]
            parent = None
            if last["follow_up"]:
                parent = (
                    db.query(InterviewTurn.id)
                    .filter_by(session_id=row.id, turn_index=last["turn_index"] - 1)
                    .scalar()
                )
            db.add(
                InterviewTurn(
                    session_id=row.id, turn_index=last["turn_index"], parent_turn_id=parent, payload=last
                )
            )
        record(
            db,
            row.student_id,
            "interview_completed"
            if row.summary
            else ("interview_answered" if row.id else "interview_started"),
            row,
            snapshot=bool(row.summary),
        )
    except StaleDataError:
        db.rollback()
        raise HTTPException(409, "Interview changed. Reopen it from history.")
    return view(row)


def start(setup: Setup, db, student):
    company = db.query(StudentProfile.company_type).filter_by(student_id=student).scalar() or "product"
    template = role_template(setup.role, company)
    emphasis = {
        "product": ["algorithms", "system design"],
        "service": ["aptitude", "CS fundamentals", "communication"],
        "startup": ["project depth", "applied skills"],
    }[company]
    topics = template["interview_topics"] if template["role"] == setup.role else [setup.role]
    data = dict(**setup.model_dump(), company_type=company, topics=topics, emphasis=emphasis)
    db.rollback()
    return advance(db, Interview(student_id=student, setup=data))


def history(db, student):
    rows = db.query(Interview).options(defer(Interview.turns)).filter_by(student_id=student)
    return [view(row, False) for row in rows.order_by(Interview.created_at.desc())]


def pending(db, student, session_id, action):
    row = load(db, student, session_id)
    if not row.current or row.current["turn_index"] != action.turn_index:
        raise HTTPException(409, "Interview changed. Reopen it from history.")
    return row


def answer(session_id: str, body: Answer, db, student):
    row = pending(db, student, session_id, body)
    text = body.answer.strip()
    if len(text.split()) < 3 or sum(c.isalnum() for c in text) < 5:
        raise HTTPException(422, "Please answer in a few words or a full sentence.")
    return advance(db, row, answer=text, input_mode=body.input_mode, speech_timing=body.speech_timing)


def finish(session_id: str, body, db, student):
    row = pending(db, student, session_id, body)
    if not row.turns:
        raise HTTPException(422, "Submit at least one answer before finishing.")
    return advance(db, row, finish=True)
