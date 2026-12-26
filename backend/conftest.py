"""Never read provider keys or connect to a developer database in the test suite."""

import os

os.environ.update(
    ENVIRONMENT="test",
    DATABASE_URL="sqlite://",
    DEV_MOCK_AUTH="true",
    JWT_SECRET="test-only-" + "a" * 36,
    NVIDIA_API_KEY="test",
    GROQ_API_KEY="",
    TAVILY_API_KEY="",
    SENTRY_DSN="",
    CLERK_JWT_ISSUER="",
    CLERK_JWKS_URL="",
    LLM_PROVIDER="nvidia",
    AI_PER_MINUTE="10000",
    IP_PER_MINUTE="20000",
)


import pytest


@pytest.fixture(autouse=True)
def offline_providers(monkeypatch):
    import httpx

    def deny(*args, **kwargs):
        raise AssertionError("External provider calls must be mocked in offline tests.")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", deny)
