from datetime import datetime
from typing import Optional

from pydantic import BaseModel, EmailStr, Field, field_validator


class Credentials(BaseModel):
    @field_validator("password", check_fields=False)
    @classmethod
    def valid_length(cls, value):
        if len(value.encode("utf-8")) > 72:
            raise ValueError("Password must fit in 72 UTF-8 bytes")
        return value


class StudentRegister(Credentials):
    full_name: str = Field(..., min_length=2, max_length=100, description="Student full name")
    email: EmailStr = Field(..., description="Student college/personal email")
    password: str = Field(
        ..., min_length=6, max_length=128, description="Account password (min 6 chars)"
    )


class StudentLogin(Credentials):
    email: EmailStr = Field(..., description="Registered email")
    password: str = Field(..., description="Account password")


class StudentAuthResponse(BaseModel):
    id: str
    email: str | None = None
    full_name: Optional[str] = None
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    student: StudentAuthResponse
