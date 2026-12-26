from datetime import date, datetime
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field


class TaskStatusEnum(str, Enum):
    PENDING = "pending"
    COMPLETED = "completed"


class SourceTypeEnum(str, Enum):
    GENERATED = "generated"
    INTERVIEW = "interview"
    RESUME = "resume"


class AdaptationStatusEnum(str, Enum):
    PROPOSED = "proposed"
    APPLIED = "applied"
    REJECTED = "rejected"


class RoadmapTaskBase(BaseModel):
    title: str = Field(..., min_length=1, max_length=500)
    estimated_hours: float = Field(..., ge=0.5, le=8.0)
    success_criteria: str = Field(..., min_length=1)
    topic_tags: List[str] = Field(default_factory=list)
    status: TaskStatusEnum = TaskStatusEnum.PENDING
    due_date: Optional[date] = None
    source: SourceTypeEnum = SourceTypeEnum.GENERATED


class RoadmapTaskCreate(RoadmapTaskBase):
    pass


class RoadmapTaskUpdate(BaseModel):
    model_config = {"str_strip_whitespace": True, "extra": "forbid"}
    title: Optional[str] = Field(None, min_length=1, max_length=500)
    estimated_hours: Optional[float] = Field(None, ge=0.5, le=8.0)
    success_criteria: Optional[str] = Field(None, min_length=1, max_length=4000)
    topic_tags: Optional[List[str]] = None
    status: Optional[TaskStatusEnum] = None
    due_date: Optional[date] = None


class RoadmapTaskResponse(RoadmapTaskBase):
    id: str
    roadmap_id: str
    phase_id: str
    position: int
    completed_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class RoadmapPhaseBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None


class RoadmapPhaseCreate(RoadmapPhaseBase):
    pass


class RoadmapPhaseResponse(RoadmapPhaseBase):
    id: str
    roadmap_id: str
    position: int
    tasks: List[RoadmapTaskResponse] = []

    model_config = {"from_attributes": True}


class RoadmapBase(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    target_role: str = Field(..., min_length=1, max_length=100)
    total_estimated_hours: float = Field(..., ge=0)
    source: SourceTypeEnum = SourceTypeEnum.GENERATED
    prompt_version: Optional[str] = None
    model: Optional[str] = None


class RoadmapCreate(RoadmapBase):
    pass


class RoadmapResponse(RoadmapBase):
    id: str
    student_id: str
    version: int
    is_active: bool
    created_at: datetime
    phases: List[RoadmapPhaseResponse] = []

    model_config = {"from_attributes": True}


class RoadmapGenerationRequest(BaseModel):
    force_regenerate: bool = False


class RoadmapAdaptationResponse(BaseModel):
    id: str
    roadmap_id: str
    source_type: str
    source_id: str
    proposed_tasks: List[dict]
    status: AdaptationStatusEnum
    created_at: datetime

    model_config = {"from_attributes": True}


class RoadmapAdaptationAction(BaseModel):
    action: str = Field(..., pattern="^(approve|reject)$")


class RoadmapAdaptationCreate(BaseModel):
    source_type: str = Field(..., pattern="^(interview|resume)$")
    source_id: str = Field(..., min_length=1, max_length=100)
    model_config = {"extra": "forbid", "str_strip_whitespace": True}


class TaskCompletionRequest(BaseModel):
    status: TaskStatusEnum


# Alias for backward compatibility with graph imports
RoadmapTask = RoadmapTaskResponse


class PlannedTask(BaseModel):
    """Only editable content can originate in a generated task."""

    model_config = {"str_strip_whitespace": True}
    title: str = Field(min_length=1, max_length=500)
    estimated_hours: float = Field(ge=0.5, le=8)
    success_criteria: str = Field(min_length=1, max_length=4000)
    topic_tags: list[str] = Field(min_length=1, max_length=12)


class PlannedPhase(RoadmapPhaseBase):
    model_config = {"str_strip_whitespace": True}
    tasks: list[PlannedTask] = Field(min_length=1)


class Plan(BaseModel):
    model_config = {"str_strip_whitespace": True}
    title: str = Field(min_length=1, max_length=255)
    target_role: str = Field(min_length=1, max_length=100)
    phases: list[PlannedPhase] = Field(min_length=1)


class Gaps(BaseModel):
    critical_gaps: list[str]
    moderate_gaps: list[str] = []
    strengths: list[str] = []
    priority_topics: list[str] = []
