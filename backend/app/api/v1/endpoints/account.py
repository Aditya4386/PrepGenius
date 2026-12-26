from fastapi import APIRouter

from app.core.security import Database, StudentId
from app.modules.auth.schemas import StudentAuthResponse
from app.modules.dashboard.models import Activity, ScoreSnapshot
from app.modules.dashboard.service import Dashboard, dashboard
from app.modules.interview.models import Interview, InterviewTurn
from app.modules.learning.models import LearningQuery
from app.modules.profile.models import Student, StudentProfile
from app.modules.resume.models import ResumeAnalysis, ResumeBuilderSession
from app.modules.roadmap.models import Roadmap, RoadmapAdaptation, RoadmapPhase, RoadmapTask

router = APIRouter(tags=["Student"])


@router.get("/me", response_model=StudentAuthResponse)
def me(db: Database, student: StudentId):
    return db.get(Student, student)


@router.get("/dashboard")
def get_dashboard(db: Database, student: StudentId) -> Dashboard:
    return dashboard(db, student)


@router.delete("/me/data", status_code=204)
def erase_data(db: Database, student: StudentId):
    """Keep sign-in credentials and shared knowledge. Remove personal module data."""
    sessions = db.query(Interview.id).filter_by(student_id=student)
    db.query(InterviewTurn).filter(InterviewTurn.session_id.in_(sessions)).delete(
        synchronize_session=False
    )
    ids = db.query(Roadmap.id).filter_by(student_id=student)
    for model in (RoadmapTask, RoadmapAdaptation, RoadmapPhase):
        db.query(model).filter(model.roadmap_id.in_(ids)).delete(synchronize_session=False)
    for model in (
        Roadmap,
        Interview,
        ResumeAnalysis,
        ResumeBuilderSession,
        LearningQuery,
        ScoreSnapshot,
        Activity,
        StudentProfile,
    ):
        db.query(model).filter_by(student_id=student).delete(synchronize_session=False)
    db.commit()
