from datetime import date, datetime, timezone
from math import ceil

from fastapi import HTTPException
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.graphs.supervisor import run_workflow
from app.modules.adaptation.graph import Proposal
from app.modules.dashboard.service import record
from app.modules.interview.models import Interview
from app.modules.profile.models import Student, StudentProfile
from app.modules.profile.service import is_profile_complete
from app.modules.resume.models import ResumeAnalysis

from .models import Roadmap, RoadmapAdaptation, RoadmapPhase, RoadmapTask
from .schemas import Plan


def calculate_planning_weeks(deadline: date | None) -> int:
    if not deadline:
        return 12
    days = (deadline - date.today()).days
    if days <= 0:
        raise HTTPException(400, "Set a future preparation deadline.")
    return ceil(days / 7)


def plans(db, student):
    return (
        db.query(Roadmap)
        .options(selectinload(Roadmap.phases).selectinload(RoadmapPhase.tasks))
        .filter_by(student_id=student)
    )


def load(db, student, roadmap_id=None):
    query = plans(db, student)
    row = (query.filter_by(id=roadmap_id) if roadmap_id else query.filter_by(is_active=True)).first()
    if not row:
        raise HTTPException(404, "Roadmap not found.")
    return row


def lock(db, student):
    # All version switches and task mutations acquire locks in the same order.
    db.query(Student).filter_by(id=student).with_for_update().one()
    return db.query(Roadmap).filter_by(student_id=student).populate_existing().with_for_update().all()


def profile_for(db, student):
    profile = db.query(StudentProfile).filter_by(student_id=student).first()
    if not profile or not is_profile_complete(profile):
        raise HTTPException(400, "Profile incomplete. Set role, company type, skills and weekly hours.")
    return profile


def available(db, student, roadmap):
    profile = profile_for(db, student)
    budget = profile.weekly_study_hours * calculate_planning_weeks(profile.preparation_deadline)
    pending = sum(t.estimated_hours for p in roadmap.phases for t in p.tasks if t.status == "pending")
    return budget - pending


def generate(db, student, request):
    profile = profile_for(db, student)
    force = request and request.force_regenerate
    conflict = HTTPException(400, "Active roadmap exists. Set force_regenerate=true to confirm.")
    if not force and plans(db, student).filter_by(is_active=True).first():
        raise conflict
    data = dict(
        target_role=profile.target_role,
        company_type=profile.company_type,
        career_goal=profile.career_goal,
        target_companies=profile.target_companies or [],
        skills=profile.skills,
        education=[{"degree": e.get("degree")} for e in profile.education or []],
        weekly_hours=profile.weekly_study_hours,
        planning_weeks=calculate_planning_weeks(profile.preparation_deadline),
        prep_deadline=str(profile.preparation_deadline or "Not specified"),
    )
    db.rollback()
    result = run_workflow("roadmap_generate", student, data)
    plan = Plan.model_validate(result["final_roadmap"])
    versions = lock(db, student)
    if not force and any(v.is_active for v in versions):
        raise conflict
    for v in versions:
        v.is_active = False
    row = Roadmap(
        student_id=student,
        version=max((v.version for v in versions), default=0) + 1,
        is_active=True,
        title=plan.title,
        target_role=data["target_role"],
        prompt_version=settings.PROMPT_VERSION,
        model=result["model"],
        total_estimated_hours=sum(t.estimated_hours for p in plan.phases for t in p.tasks),
    )
    db.add(row)
    db.flush()
    for i, p in enumerate(plan.phases, 1):
        phase = RoadmapPhase(name=p.name, description=p.description, position=i)
        row.phases.append(phase)
        for j, t in enumerate(p.tasks, 1):
            phase.tasks.append(RoadmapTask(roadmap_id=row.id, position=j, **t.model_dump()))
    if available(db, student, row) < 0 or profile_for(db, student).target_role != row.target_role:
        raise HTTPException(409, "Profile changed. Regenerate the roadmap.")
    record(db, student, "roadmap_generated", row, snapshot=True)
    return row


def activate(db, student, roadmap_id):
    versions = lock(db, student)
    selected = next((v for v in versions if v.id == roadmap_id), None)
    if not selected:
        raise HTTPException(404, "Roadmap not found.")
    for v in versions:
        v.is_active = v is selected
    record(db, student, "roadmap_activated", selected, snapshot=True)
    return selected


def update_task(db, student, task_id, request):
    lock(db, student)
    task = (
        db.query(RoadmapTask)
        .join(Roadmap)
        .filter(Roadmap.student_id == student, Roadmap.is_active.is_(True), RoadmapTask.id == task_id)
        .with_for_update()
        .first()
    )
    if not task:
        raise HTTPException(404, "Task not found.")
    row = load(db, student)
    old_hours = task.estimated_hours
    was_completed = task.status == "completed"
    for key, value in request.model_dump(exclude_unset=True).items():
        if value is None and key != "due_date":
            raise HTTPException(422, "Only due_date can be cleared.")
        if key == "status":
            if value.value != task.status:
                task.completed_at = datetime.now(timezone.utc) if value == "completed" else None
            value = value.value
        setattr(task, key, value)
    row.total_estimated_hours += task.estimated_hours - old_hours
    if (task.estimated_hours > old_hours or (was_completed and task.status == "pending")) and available(
        db, student, row
    ) < 0:
        db.rollback()
        raise HTTPException(409, "Task exceeds available study hours.")
    record(db, student, "task_updated", task, snapshot=True)
    return task


def source_topics(db, student, request):
    if request.source_type == "interview":
        source = db.query(Interview).filter_by(student_id=student, id=request.source_id).first()
        if not source:
            raise HTTPException(404, "Interview not found.")
        if not source.summary:
            raise HTTPException(409, "Finish the interview first.")
        topics = source.summary.get("weak_topics", [])
    else:
        source = db.query(ResumeAnalysis).filter_by(student_id=student, id=request.source_id).first()
        if not source:
            raise HTTPException(404, "Analysis not found.")
        match = (source.feedback or {}).get("job_match_analysis") or {}
        topics = match.get("missing_skills", [])
    if not topics:
        raise HTTPException(422, "No measured gaps for this result.")
    return topics[:15]


def propose(db, student, request):
    row = load(db, student)
    roadmap_id = row.id
    data = dict(
        role=row.target_role,
        topics=source_topics(db, student, request),
        remaining=available(db, student, row),
    )
    if data["remaining"] < 0.5:
        raise HTTPException(409, "No remaining study hours.")
    db.rollback()
    proposal = run_workflow("roadmap_adapt", student, data)["proposal"]
    lock(db, student)
    row = load(db, student)
    if row.id != roadmap_id or sum(t.estimated_hours for t in proposal.tasks) > available(
        db, student, row
    ):
        raise HTTPException(409, "Roadmap changed. Request a new proposal.")
    item = RoadmapAdaptation(
        roadmap_id=row.id, **request.model_dump(), proposed_tasks=proposal.model_dump()["tasks"]
    )
    db.add(item)
    record(db, student, "adaptation_proposed", item)
    return item


def decide(db, student, adaptation_id, approve):
    lock(db, student)
    item = (
        db.query(RoadmapAdaptation)
        .join(Roadmap)
        .filter(Roadmap.student_id == student, RoadmapAdaptation.id == adaptation_id)
        .with_for_update()
        .first()
    )
    if not item:
        raise HTTPException(404, "Adaptation not found.")
    row = load(db, student)
    if item.status != "proposed" or item.roadmap_id != row.id:
        raise HTTPException(409, "Proposal was already decided or roadmap is inactive.")
    if approve:
        tasks = Proposal(tasks=item.proposed_tasks).tasks
        hours = sum(t.estimated_hours for t in tasks)
        if hours > available(db, student, row):
            raise HTTPException(409, "Proposal exceeds available study hours.")
        phase = RoadmapPhase(name="Targeted practice", position=len(row.phases) + 1)
        row.phases.append(phase)
        for i, t in enumerate(tasks, 1):
            phase.tasks.append(
                RoadmapTask(roadmap_id=row.id, source=item.source_type, position=i, **t.model_dump())
            )
        row.total_estimated_hours += hours
    item.status = "applied" if approve else "rejected"
    record(db, student, "adaptation_" + item.status, item, snapshot=approve)
    return item
