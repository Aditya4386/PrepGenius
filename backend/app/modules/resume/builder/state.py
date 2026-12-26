from typing import TypedDict

from pydantic import BaseModel, Field

SECTIONS = ("contact", "education", "skills", "projects", "experience", "achievements", "summary")


class Keywords(BaseModel):
    keywords: list[str] = Field(max_length=40)


class Review(BaseModel):
    followup_question: str | None = Field(None, max_length=500)
    next_question: str | None = Field(None, min_length=3, max_length=500)
    # The model may select and order facts, never author new claims.
    line_order: list[int] = Field(default_factory=list, max_length=100)


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class BuilderState(TypedDict, total=False):
    job_title: str
    job_description: str
    section: str
    answers: list[str]
    prior: list[str]
    progress: dict
    draft: str
    followup_question: str | None
