from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Integer, String, UniqueConstraint

from app.db.base import Base


class Interview(Base):
    __tablename__ = "interview_sessions"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    student_id = Column(
        String(255), ForeignKey("students.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at = Column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None)
    )
    version = Column(Integer, nullable=False)
    setup = Column(JSON, nullable=False)
    current = Column(JSON)
    turns = Column(JSON, nullable=False, default=list)
    summary = Column(JSON)
    ended_at = Column(DateTime, index=True)
    model = Column(String(100))
    prompt_version = Column(String(50))

    # Reject overlapping updates from multiple tabs.
    __mapper_args__ = {"version_id_col": version}


class InterviewTurn(Base):
    __tablename__ = "interview_turns"
    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    session_id = Column(
        String(36), ForeignKey("interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    turn_index = Column(Integer, nullable=False)
    parent_turn_id = Column(String(36))
    payload = Column(JSON, nullable=False)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    __table_args__ = (UniqueConstraint("session_id", "turn_index", name="uq_interview_turn"),)
