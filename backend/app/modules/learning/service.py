"""
service.py — Learning Assistant service layer.

Orchestrates the learning subgraph and handles persistence.
"""

import logging
from typing import List, Optional

from sqlalchemy.orm import Session

from app.modules.learning.models import LearningQuery
from app.modules.learning.schemas import LearningQueryResponse, LearningResponse

logger = logging.getLogger(__name__)


def ask_question(
    db: Session,
    student_id: str,
    question: str,
) -> LearningResponse:
    """
    Process a learning question through the RAG pipeline.

    Args:
        db: Database session
        student_id: Authenticated student ID
        question: Student's question

    Returns:
        LearningResponse with answer, citations, and metadata

    Raises:
        LLMError: If LLM calls fail irrecoverably
        ValueError: If graph execution fails
    """
    from app.core.config import settings
    from app.graphs.supervisor import run_workflow
    from app.modules.dashboard.service import record

    db.rollback()
    result = run_workflow("learning_ask", student_id, {"question": question, "db": db})
    response = LearningResponse.model_validate(result["final_response"])
    row = LearningQuery(
        student_id=student_id,
        question=question,
        model=result["model"],
        prompt_version=settings.PROMPT_VERSION,
        verified=str(response.verified).lower(),
        **response.model_dump(exclude={"verified"}),
    )
    db.add(row)
    record(db, student_id, "learning_asked", row)
    return response


def get_learning_history(
    db: Session,
    student_id: str,
    limit: int = 50,
    offset: int = 0,
) -> List[LearningQueryResponse]:
    """Retrieve learning query history for a student."""
    queries = (
        db.query(LearningQuery)
        .filter(LearningQuery.student_id == student_id)
        .order_by(LearningQuery.created_at.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )

    return [LearningQueryResponse.model_validate(q) for q in queries]


def get_learning_query(
    db: Session,
    student_id: str,
    query_id: str,
) -> Optional[LearningQueryResponse]:
    """Retrieve a specific learning query by ID."""
    query = (
        db.query(LearningQuery)
        .filter(LearningQuery.student_id == student_id, LearningQuery.id == query_id)
        .first()
    )

    if not query:
        return None

    return LearningQueryResponse.model_validate(query)
