from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import Column, DateTime, Float, ForeignKey, Index, Integer, String

from app.db.base import Base


class StudentEvent:
    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    student_id = Column(String(255), ForeignKey("students.id", ondelete="CASCADE"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class ScoreSnapshot(StudentEvent, Base):
    __tablename__ = "score_snapshots"
    learning_completion = Column(Float)
    resume_score = Column(Float)
    interview_score = Column(Float)
    readiness = Column(Float)
    components_included = Column(Integer, nullable=False)
    __table_args__ = (Index("ix_snapshot_student_created", "student_id", "created_at"),)


class Activity(StudentEvent, Base):
    __tablename__ = "activity_logs"
    event_type = Column(String(64), nullable=False)
    ref_id = Column(String(36), nullable=False)
    __table_args__ = (Index("ix_activity_student_created", "student_id", "created_at"),)
