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
