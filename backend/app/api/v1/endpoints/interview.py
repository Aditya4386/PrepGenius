import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session, defer
from sqlalchemy.orm.exc import StaleDataError

from app.core.security import get_current_student_id
from app.db.session import get_db
from app.modules.interview.graph import interview_graph
from app.modules.interview.models import Interview

router = APIRouter(prefix="/interviews", tags=["Mock interviews"])
Database = Annotated[Session, Depends(get_db)]
Student = Annotated[str, Depends(get_current_student_id)]


class Setup(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    role: str = Field(min_length=2, max_length=100)
    type: Literal["technical", "hr", "mixed"] = "mixed"
    topic: str = Field(default="General", min_length=1, max_length=120)
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    count: int = Field(default=5, ge=1, le=10)
    max_followups: int = Field(default=1, ge=0, le=2)


class Action(BaseModel):
    turn_index: int = Field(ge=1)


class Answer(Action):
    answer: str = Field(max_length=4000)


def load(db, student, session_id):
    row = db.query(Interview).filter_by(id=session_id, student_id=student).first()
    if not row:
        raise HTTPException(404, "Interview not found.")
    return row


def view(row, detail=True):
    data = dict(id=row.id, setup=row.setup, created_at=row.created_at.isoformat() + "Z",
                current=row.current, summary=row.summary)
    if detail and row.summary:
        data["turns"] = row.turns
    return data


def advance(db, row, **action):
    state = dict(setup=row.setup, current=row.current, turns=row.turns or [], **action)
    if row.id:
        db.expunge(row)
        db.rollback()  # Release the read transaction before calling the model.
    try:
        result = interview_graph.invoke(state)
    except Exception as error:
        logging.getLogger(__name__).warning("Interview generation failed (%s)", type(error).__name__)
        raise HTTPException(503, "Interview AI unavailable. Check the model configuration or retry.") from error
    if result.get("repeat"):
        raise HTTPException(422, "Please rephrase your answer and try again.")
    row.current = result["current"]
    row.turns = result["turns"]
    row.summary = result.get("summary")
    db.add(row)
    try:
        db.commit()
    except StaleDataError:
        db.rollback()
        raise HTTPException(409, "Interview changed. Reopen it from history.")
    return view(row)


@router.post("", status_code=201)
def start(setup: Setup, db: Database, student: Student):
    return advance(db, Interview(student_id=student, setup=setup.model_dump()))


@router.get("")
def history(db: Database, student: Student):
    rows = db.query(Interview).options(defer(Interview.turns)).filter_by(student_id=student)
    return [view(row, False) for row in rows.order_by(Interview.created_at.desc())]


@router.get("/{session_id}")
def detail(session_id: str, db: Database, student: Student):
    return view(load(db, student, session_id))


def pending(db, student, session_id, action):
    row = load(db, student, session_id)
    if not row.current or row.current["turn_index"] != action.turn_index:
        raise HTTPException(409, "Interview changed. Reopen it from history.")
    return row


@router.post("/{session_id}/answers")
def answer(session_id: str, body: Answer, db: Database, student: Student):
    row = pending(db, student, session_id, body)
    text = body.answer.strip()
    if len(text.split()) < 3 or sum(c.isalnum() for c in text) < 5:
        raise HTTPException(422, "Please answer in a few words or a full sentence.")
    return advance(db, row, answer=text)


@router.post("/{session_id}/finish")
def finish(session_id: str, body: Action, db: Database, student: Student):
    row = pending(db, student, session_id, body)
    if not row.turns:
        raise HTTPException(422, "Submit at least one answer before finishing.")
    return advance(db, row, finish=True)
