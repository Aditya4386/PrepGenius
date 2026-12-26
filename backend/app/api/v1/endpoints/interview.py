from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.security import get_current_student_id
from app.db.session import get_db

router = APIRouter(prefix="/interviews", tags=["Mock interviews"])
Database = Annotated[Session, Depends(get_db)]
Student = Annotated[str, Depends(get_current_student_id)]


from app.modules.interview import service
from app.modules.interview.schemas import Action, Answer, InterviewResponse, Setup


@router.post("", status_code=201, response_model=InterviewResponse, response_model_exclude_unset=True)
def start(setup: Setup, db: Database, student: Student):
    return service.start(setup, db, student)


@router.get("", response_model=list[InterviewResponse], response_model_exclude_unset=True)
def history(db: Database, student: Student):
    return service.history(db, student)


@router.get("/{session_id}", response_model=InterviewResponse, response_model_exclude_unset=True)
def detail(session_id: str, db: Database, student: Student):
    return service.view(service.load(db, student, session_id))


@router.post(
    "/{session_id}/answers", response_model=InterviewResponse, response_model_exclude_unset=True
)
def answer(session_id: str, body: Answer, db: Database, student: Student):
    return service.answer(session_id, body, db, student)


@router.post("/{session_id}/finish", response_model=InterviewResponse, response_model_exclude_unset=True)
def finish(session_id: str, body: Action, db: Database, student: Student):
    return service.finish(session_id, body, db, student)
