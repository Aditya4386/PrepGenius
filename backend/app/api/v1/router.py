from fastapi import APIRouter

from app.api.v1.endpoints import account, auth, health, interview, learning, profile, resume, roadmap

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(account.router)
api_router.include_router(auth.router)
api_router.include_router(profile.router)
api_router.include_router(resume.router)
api_router.include_router(roadmap.router)
api_router.include_router(learning.router)
api_router.include_router(interview.router)
