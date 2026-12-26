"""
schemas.py — Pydantic schemas for Learning Assistant module.
"""

from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class LearningAskRequest(BaseModel):
    model_config = {"str_strip_whitespace": True}
    question: str = Field(..., min_length=1, max_length=2000, description="Student's question")


class Citation(BaseModel):
    index: int
    title: str
    url: str
    source: Literal["knowledge_base", "web"] | None = None
    page: Optional[int] = None
    excerpt: Optional[str] = None
    document_id: str | None = None
    version: str | None = None
    license: str | None = None


class LearningResponse(BaseModel):
    answer: str
    route: Literal["knowledge_base", "web", "direct"]
    grounding: Literal["knowledge_base", "web", "none"]
    verified: bool
    insufficient_evidence: bool
    citations: List[Citation] = Field(default_factory=list)


class LearningQueryResponse(BaseModel):
    id: str
    insufficient_evidence: bool = False
    student_id: str
    question: str
    route: str
    grounding: str
    verified: bool
    answer: str
    citations: List[Citation] = Field(default_factory=list)
    created_at: datetime

    model_config = {"from_attributes": True}


class LearningHistoryResponse(BaseModel):
    queries: List[LearningQueryResponse]
    total: int
