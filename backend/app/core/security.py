from functools import lru_cache
from typing import Annotated

import jwt
from fastapi import Depends, Header, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.modules.profile.service import get_or_create_student


@lru_cache(maxsize=2)
def jwks(url):
    return jwt.PyJWKClient(url, timeout=5)


def subject(token: str) -> str:
    if settings.DEV_MOCK_AUTH and (token.startswith(("mock_", "dev_")) or token == "test_token"):
        return token
    options = {"require": ["sub", "exp"]}
    if jwt.get_unverified_header(token).get("alg") == "HS256":
        claims = jwt.decode(token, settings.JWT_SECRET, algorithms=["HS256"], options=options)
        if claims["sub"].startswith("std_"):
            return claims["sub"]
    elif settings.CLERK_JWKS_URL and settings.CLERK_JWT_ISSUER:
        key = jwks(settings.CLERK_JWKS_URL).get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            key.key,
            algorithms=["RS256"],
            issuer=settings.CLERK_JWT_ISSUER,
            options={**options, "verify_aud": False},
        )
        if claims.get("azp") and claims["azp"] not in settings.CORS_ORIGINS:
            raise jwt.InvalidTokenError()
        if not claims["sub"].startswith("std_"):
            return claims["sub"]
    raise jwt.InvalidTokenError()


def get_current_student_id(
    db: Session = Depends(get_db), authorization: str | None = Header(None)
) -> str:
    try:
        if not authorization and settings.DEV_MOCK_AUTH:
            student_id = "student_dev_local_001"
        else:
            scheme, token = (authorization or "").split()
            if scheme.lower() != "bearer":
                raise jwt.InvalidTokenError()
            student_id = subject(token)
        if not student_id or len(student_id) > 255:
            raise jwt.InvalidTokenError()
    except (ValueError, jwt.PyJWTError, TypeError) as exc:
        raise HTTPException(
            401, "Invalid or expired authentication token.", headers={"WWW-Authenticate": "Bearer"}
        ) from exc
    try:
        student = get_or_create_student(db, student_id)
    except IntegrityError:
        db.rollback()
        student = get_or_create_student(db, student_id)
    if not student.is_active:
        raise HTTPException(403, "Inactive account.")
    return student_id


Database = Annotated[Session, Depends(get_db)]
StudentId = Annotated[str, Depends(get_current_student_id)]
