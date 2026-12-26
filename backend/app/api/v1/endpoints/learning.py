"""
learning.py — API routes for Learning Assistant (RAG + Web Search).
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.security import get_current_student_id
from app.db.session import get_db
from app.modules.learning.models import LearningQuery
from app.modules.learning.schemas import (
    LearningAskRequest,
    LearningHistoryResponse,
    LearningQueryResponse,
    LearningResponse,
)
from app.modules.learning.service import (
    ask_question,
    get_learning_history,
    get_learning_query,
)

router = APIRouter(prefix="/learning", tags=["Learning Assistant"])


@router.post(
    "/ask",
    response_model=LearningResponse,
    summary="Ask the learning assistant",
    description=(
        "Submit a question to the Verified Learning Assistant. "
        "Routes to knowledge base, web search, or direct answer. "
        "Returns grounded answer with citations."
    ),
)
def ask_learning_question(
    request: LearningAskRequest,
    student_id: str = Depends(get_current_student_id),
    db: Session = Depends(get_db),
):
    return ask_question(db, student_id, request.question)


@router.get(
    "/history",
    response_model=LearningHistoryResponse,
    summary="Get learning question history",
    description="Retrieve past questions and answers for the authenticated student.",
)
def get_learning_history_endpoint(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    student_id: str = Depends(get_current_student_id),
    db: Session = Depends(get_db),
):
    queries = get_learning_history(db, student_id, limit, offset)
    return {
        "queries": queries,
        "total": db.query(LearningQuery).filter_by(student_id=student_id).count(),
    }


@router.get(
    "/history/{query_id}",
    response_model=LearningQueryResponse,
    summary="Get a specific learning query",
    description="Retrieve a specific learning question and answer by ID.",
)
def get_learning_query_endpoint(
    query_id: str,
    student_id: str = Depends(get_current_student_id),
    db: Session = Depends(get_db),
):
    query = get_learning_query(db, student_id, query_id)
    if not query:
        raise HTTPException(status_code=404, detail="Learning query not found")
    return query
