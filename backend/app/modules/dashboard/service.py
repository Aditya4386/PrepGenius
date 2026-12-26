from datetime import datetime
from statistics import mean

from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.modules.interview.models import Interview
from app.modules.resume.models import ResumeAnalysis
from app.modules.roadmap.models import Roadmap, RoadmapTask

from .models import Activity, ScoreSnapshot
from .readiness import WEIGHTS, readiness


class HistoryItem(BaseModel):
    id: str
    score: float
    created_at: datetime


class Event(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    event_type: str
    ref_id: str
    created_at: datetime


class Component(BaseModel):
    score: float | None
    attempted: bool
    weight: float


class Dashboard(BaseModel):
    readiness: float | None
    components_included: int
    components: dict[str, Component]
    last_updated: datetime | None
    completed_tasks: int
    pending_tasks: int
    completed_hours: float
    total_hours: float
    resume_history: list[HistoryItem]
    interview_history: list[HistoryItem]
    weak_areas: dict[str, list[str]]
    next_actions: list[str]
    recent_activity: list[Event]


def measurements(db, student, limit):
    tasks = (
        db.query(RoadmapTask)
        .join(Roadmap)
        .filter(Roadmap.student_id == student, Roadmap.is_active.is_(True))
        .all()
    )
    total = sum(t.estimated_hours for t in tasks)
    done = [t for t in tasks if t.status == "completed"]
    hours = sum(t.estimated_hours for t in done)
    resumes = (
        db.query(
            ResumeAnalysis.id,
            ResumeAnalysis.created_at,
            ResumeAnalysis.resume_score,
            ResumeAnalysis.section_scores,
        )
        .filter(ResumeAnalysis.student_id == student, ResumeAnalysis.resume_score.isnot(None))
        .order_by(ResumeAnalysis.created_at.desc(), ResumeAnalysis.id.desc())
        .limit(limit)
        .all()
    )
    interviews = (
        db.query(Interview.id, Interview.ended_at, Interview.summary)
        .filter(Interview.student_id == student, Interview.ended_at.isnot(None))
        .order_by(Interview.ended_at.desc(), Interview.id.desc())
        .limit(limit)
        .all()
    )
    scores = dict(
        roadmap=round(hours * 100 / total, 2) if total else None,
        resume=resumes[0].resume_score if resumes else None,
        interview=round(mean(i.summary["overall_score"] for i in interviews[:3]), 2)
        if interviews
        else None,
    )
    return scores, tasks, done, hours, total, resumes, interviews


def record(db: Session, student: str, event: str, row, *, snapshot=False):
    """Commit the event, domain mutation and optional score snapshot together."""
    db.flush()
    db.add(Activity(student_id=student, event_type=event, ref_id=row.id))
    if snapshot:
        scores = measurements(db, student, 3)[0]
        db.add(
            ScoreSnapshot(
                student_id=student,
                learning_completion=scores["roadmap"],
                resume_score=scores["resume"],
                interview_score=scores["interview"],
                readiness=readiness(**scores),
                components_included=sum(v is not None for v in scores.values()),
            )
        )
    db.commit()


def dashboard(db, student):
    scores, tasks, done, hours, total, resumes, interviews = measurements(db, student, 50)
    latest = (
        db.query(ScoreSnapshot)
        .filter_by(student_id=student)
        .order_by(ScoreSnapshot.created_at.desc())
        .first()
    )

    def topics(rows):
        return {tag.casefold() for t in rows for tag in t.topic_tags or []}

    sections = resumes[0].section_scores if resumes else {}
    weak = dict(
        roadmap=sorted(topics(tasks) - topics(done)),
        resume=[s for s, v in (sections or {}).items() if v is not None and v < 65]
        if isinstance(sections, dict)
        else [],
        interview=list(
            dict.fromkeys(t for i in interviews[:3] for t in i.summary.get("weak_topics", []))
        ),
    )
    actions = []
    attempted = [k for k, v in scores.items() if v is not None]
    if attempted:
        weakest = min(attempted, key=scores.get)
        suggestions = {
            "roadmap": "Complete the next pending roadmap task."
            if len(done) < len(tasks)
            else "Review your completed roadmap.",
            "resume": "Edit your weakest resume section and run the analyzer again.",
            "interview": "Request a roadmap adaptation for your interview weak topics."
            if weak["interview"]
            else "Practice a harder interview.",
        }
        actions.append(suggestions[weakest])
    for k, action in zip(
        WEIGHTS, ["Generate a roadmap.", "Analyze a resume.", "Complete a mock interview."]
    ):
        if scores[k] is None:
            actions.append(action)
    return Dashboard(
        readiness=readiness(**scores),
        components_included=len(attempted),
        components={
            k: Component(score=v, weight=WEIGHTS[k], attempted=v is not None) for k, v in scores.items()
        },
        last_updated=latest.created_at if latest else None,
        completed_tasks=len(done),
        pending_tasks=len(tasks) - len(done),
        completed_hours=hours,
        total_hours=total,
        weak_areas=weak,
        next_actions=actions,
        resume_history=[
            HistoryItem(id=r.id, score=r.resume_score, created_at=r.created_at) for r in resumes
        ],
        interview_history=[
            HistoryItem(id=i.id, score=i.summary["overall_score"], created_at=i.ended_at)
            for i in interviews
        ],
        recent_activity=db.query(Activity)
        .filter_by(student_id=student)
        .order_by(Activity.created_at.desc())
        .limit(20)
        .all(),
    )
