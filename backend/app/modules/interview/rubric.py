"""Transcript rubric v1. Each dimension is graded 0–10, weighted to 100."""

from typing import Annotated

from pydantic import BaseModel, Field

VERSION = 1
WEIGHTS = {
    "technical": dict(correctness=35, relevance=20, completeness=20, communication=15, reasoning=10),
    "hr": dict(relevance=30, completeness=25, communication=25, reasoning=20),
}

Grade = Annotated[int, Field(ge=0, le=10)]
Text = Annotated[str, Field(min_length=1, max_length=1500)]


class Evaluation(BaseModel):
    intelligible: bool
    correctness: Grade | None
    relevance: Grade
    completeness: Grade
    communication: Grade
    reasoning: Grade
    feedback: Text
    improvement: Text


def grade(kind, evaluation):
    scores = {k: getattr(evaluation, k) for k in WEIGHTS[kind]}
    if None in scores.values():
        raise ValueError("Missing technical score")
    total = sum(weight * scores[key] for key, weight in WEIGHTS[kind].items())
    return dict(
        dimensions=scores,
        score=round(total / 10, 1),
        feedback=evaluation.feedback,
        improvement=evaluation.improvement,
        rubric_version=VERSION,
    )
