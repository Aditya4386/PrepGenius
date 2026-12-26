from secrets import token_urlsafe
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True
    )
    PROJECT_NAME: str = "PrepGenius"
    API_V1_STR: str = "/api/v1"
    ENVIRONMENT: Literal["development", "test", "production"] = "development"
    MYSQL_USER: str = "root"
    MYSQL_PASSWORD: str = ""
    MYSQL_HOST: str = "localhost"
    MYSQL_PORT: int = 3306
    MYSQL_DB: str = "prepgenius"
    DATABASE_URL: str | None = None
    DATABASE_TLS: bool = False
    DATABASE_CA: str | None = None
    JWT_SECRET: str = Field(default_factory=lambda: token_urlsafe(48))
    JWT_ALGORITHM: Literal["HS256"] = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7
    CLERK_JWT_ISSUER: str = ""
    CLERK_JWKS_URL: str = ""
    DEV_MOCK_AUTH: bool = False
    CORS_ORIGINS: list[str] = [
        "http://localhost:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8000",
    ]
    NVIDIA_API_KEY: str = ""
    NVIDIA_BASE_URL: str = "https://integrate.api.nvidia.com/v1"
    NVIDIA_DEFAULT_MODEL: str = "nvidia/nemotron-3.5-lightning-30b-a3b"
    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "openai/gpt-oss-20b"
    GROQ_TEMPERATURE: float = 0.2
    LLM_PROVIDER: Literal["nvidia", "groq"] = "nvidia"
    SENTRY_DSN: str = Field(default="", repr=False)
    TAVILY_API_KEY: str = ""
    MAX_UPLOAD_SIZE_MB: int = Field(5, ge=1)
    MAX_TEXT_CHARS_FOR_PROMPT: int = Field(8000, ge=100, le=15000)
    MAX_PDF_PAGES: int = Field(10, ge=1)
    EMBEDDING_MODEL: str = "sentence-transformers/all-MiniLM-L6-v2"
    KB_TOP_K: int = Field(5, ge=1, le=20)
    KB_DISTANCE_THRESHOLD: float = Field(0.55, ge=0, le=2)
    PROMPT_VERSION: str = Field("v2", max_length=50)
    AI_PER_MINUTE: int = Field(20, ge=1)
    IP_PER_MINUTE: int = Field(120, ge=1)
    LLM_TIMEOUT_SECONDS: int = Field(40, ge=1)

    def get_database_url(self) -> str:
        return self.DATABASE_URL or URL.create(
            "mysql+pymysql",
            username=self.MYSQL_USER,
            password=self.MYSQL_PASSWORD,
            host=self.MYSQL_HOST,
            port=self.MYSQL_PORT,
            database=self.MYSQL_DB,
            query={"charset": "utf8mb4"},
        ).render_as_string(hide_password=False)

    @model_validator(mode="after")
    def check_settings(self):
        if any("*" in o for o in self.CORS_ORIGINS):
            raise ValueError("Use explicit origins")
        if self.ENVIRONMENT == "production":
            if (
                self.DEV_MOCK_AUTH
                or "JWT_SECRET" not in self.model_fields_set
                or len(self.JWT_SECRET) < 32
            ):
                raise ValueError("Disable mock auth and set a strong JWT secret")
            if not self.CORS_ORIGINS or any(not o.startswith("https://") for o in self.CORS_ORIGINS):
                raise ValueError("Set explicit production HTTPS origins")
            if not self.DATABASE_TLS or make_url(self.get_database_url()).drivername != "mysql+pymysql":
                raise ValueError("Use TiDB with TLS in production")
            if not all(v.startswith("https://") for v in (self.CLERK_JWKS_URL, self.CLERK_JWT_ISSUER)):
                raise ValueError("Configure Clerk issuer and JWKS URLs")
        return self

    @property
    def max_upload_size_bytes(self) -> int:
        return self.MAX_UPLOAD_SIZE_MB * 1024 * 1024


settings = Settings()
