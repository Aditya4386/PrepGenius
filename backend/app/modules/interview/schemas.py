from datetime import datetime
from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator

from .speech import SpeechMetrics, SpeechTiming


class Setup(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    role: str = Field(min_length=2, max_length=100)
    type: Literal["technical", "hr", "mixed"] = Field(
        default="mixed", validation_alias=AliasChoices("type", "interview_type")
    )
    topic: str = Field(default="General", min_length=1, max_length=120)
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    count: int = Field(default=5, ge=1, le=10)
    max_followups: int = Field(default=1, ge=0, le=2)


class Action(BaseModel):
    turn_index: int = Field(ge=1)


class Answer(Action):
    input_mode: Literal["voice", "text"] = Field(
        default="text", description="Defaults to voice when speech_timing is supplied."
    )
    answer: str = Field(max_length=4000)
    speech_timing: SpeechTiming | None = None

    @model_validator(mode="after")
    def check_mode(self):
        if self.speech_timing is not None:
            if "input_mode" in self.model_fields_set and self.input_mode == "text":
                raise ValueError("Text answers cannot include speech timing.")
            self.input_mode = "voice"
        return self


class Prompt(BaseModel):
    question: str
    topic: str
    kind: Literal["hr", "technical"]
    number: int
    turn_index: int
    follow_up: int


class GradedTurn(Prompt):
    answer: str
    input_mode: Literal["text", "voice"] = "text"
    speech_metrics: SpeechMetrics | None = None
    score: float = Field(ge=0, le=100)
    feedback: str
    improvement: str
    dimensions: dict[str, int]
    rubric_version: int


class Summary(BaseModel):
    overall_score: float = Field(ge=0, le=100)
    weak_topics: list[str]
    strengths: str
    next_steps: str
    topic_scores: dict[str, float] = {}


class InterviewResponse(BaseModel):
    id: str
    setup: dict
    created_at: datetime
    ended_at: datetime | None
    status: Literal["in_progress", "completed"]
    current: Prompt | None
    summary: Summary | None
    turns: list[GradedTurn] | None = None
