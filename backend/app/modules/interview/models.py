from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import JSON, Column, DateTime, Integer, String
from app.db.base import Base


class Interview(Base):
    __tablename__ = "interview_sessions"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    student_id = Column(String(255), nullable=False, index=True)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))
    version = Column(Integer, nullable=False)
    setup = Column(JSON, nullable=False)
    current = Column(JSON)
    turns = Column(JSON, nullable=False, default=list)
    summary = Column(JSON)

    # Reject overlapping updates from multiple tabs.
    __mapper_args__ = {"version_id_col": version}
