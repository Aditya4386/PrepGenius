from fastapi import APIRouter, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.core.security import Database, StudentId

router = APIRouter(tags=["Health"])


@router.get("/health")
def health_check(db: Database):
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(503, "Database unavailable.") from exc
    return {"status": "healthy", "database": "connected"}


@router.get("/v1/models")
def list_models(student: StudentId):
    return {
        "object": "list",
        "data": [
            {"id": f"{provider}/{model}", "object": "model", "owned_by": provider}
            for provider, model in (
                ("nvidia", settings.NVIDIA_DEFAULT_MODEL),
                ("groq", settings.GROQ_MODEL),
            )
        ],
    }
