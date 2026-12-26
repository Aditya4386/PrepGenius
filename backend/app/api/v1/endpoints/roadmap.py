from fastapi import APIRouter

from app.core.security import Database, StudentId
from app.modules.roadmap import service
from app.modules.roadmap.models import Roadmap, RoadmapAdaptation
from app.modules.roadmap.schemas import (
    RoadmapAdaptationAction,
    RoadmapAdaptationCreate,
    RoadmapAdaptationResponse,
    RoadmapGenerationRequest,
    RoadmapResponse,
    RoadmapTaskResponse,
    RoadmapTaskUpdate,
    TaskCompletionRequest,
)

router = APIRouter(tags=["Roadmap"])


@router.post("/roadmaps", response_model=RoadmapResponse)
@router.post("/roadmap/generate", response_model=RoadmapResponse)
def generate(db: Database, student: StudentId, request: RoadmapGenerationRequest | None = None):
    return service.generate(db, student, request)


@router.get("/roadmap", response_model=RoadmapResponse)
@router.get("/roadmaps/active", response_model=RoadmapResponse)
def current(db: Database, student: StudentId):
    return service.load(db, student)


@router.get("/roadmap/history", response_model=list[RoadmapResponse])
@router.get("/roadmaps", response_model=list[RoadmapResponse])
def history(db: Database, student: StudentId):
    return service.plans(db, student).order_by(Roadmap.version.desc()).all()


@router.get("/roadmap/completion")
def completion(db: Database, student: StudentId):
    row = service.plans(db, student).filter_by(is_active=True).first()
    hours = (
        sum(t.estimated_hours for p in row.phases for t in p.tasks if t.status == "completed")
        if row
        else 0
    )
    return {
        "completion_percentage": round(hours * 100 / row.total_estimated_hours, 2)
        if row and row.total_estimated_hours
        else 0.0
    }


@router.get("/roadmaps/{roadmap_id}", response_model=RoadmapResponse)
def detail(roadmap_id: str, db: Database, student: StudentId):
    return service.load(db, student, roadmap_id)


@router.post("/roadmaps/{roadmap_id}/activate", response_model=RoadmapResponse)
def activate(roadmap_id: str, db: Database, student: StudentId):
    return service.activate(db, student, roadmap_id)


@router.patch("/roadmap/tasks/{task_id}/status")
def status(task_id: str, request: TaskCompletionRequest, db: Database, student: StudentId):
    task = service.update_task(db, student, task_id, request)
    return {"message": "Task status updated", "task_id": task.id, "status": task.status}


@router.patch("/roadmap/tasks/{task_id}")
@router.patch("/roadmaps/tasks/{task_id}")
def edit(task_id: str, request: RoadmapTaskUpdate, db: Database, student: StudentId):
    task = service.update_task(db, student, task_id, request)
    return {
        "message": "Task updated",
        "task_id": task.id,
        **RoadmapTaskResponse.model_validate(task).model_dump(),
    }


@router.post("/roadmap/adaptations", response_model=RoadmapAdaptationResponse)
@router.post("/roadmaps/active/adaptations", response_model=RoadmapAdaptationResponse)
def propose(request: RoadmapAdaptationCreate, db: Database, student: StudentId):
    return service.propose(db, student, request)


@router.get("/roadmap/adaptations", response_model=list[RoadmapAdaptationResponse])
@router.get("/roadmaps/active/adaptations", response_model=list[RoadmapAdaptationResponse])
def proposals(db: Database, student: StudentId):
    return (
        db.query(RoadmapAdaptation)
        .join(Roadmap)
        .filter(Roadmap.student_id == student, Roadmap.is_active.is_(True))
        .order_by(RoadmapAdaptation.created_at.desc())
        .all()
    )


@router.post("/roadmap/adaptations/{adaptation_id}/action")
def decide(adaptation_id: str, action: RoadmapAdaptationAction, db: Database, student: StudentId):
    item = service.decide(db, student, adaptation_id, action.action == "approve")
    return {"message": "Adaptation " + item.status}


@router.post("/roadmaps/adaptations/{adaptation_id}/apply", response_model=RoadmapAdaptationResponse)
def approve(adaptation_id: str, db: Database, student: StudentId):
    return service.decide(db, student, adaptation_id, True)
