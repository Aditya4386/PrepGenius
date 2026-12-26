from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import jwt
import pymupdf
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from langchain_core.messages import AIMessage
from pydantic import BaseModel

from app.core import security
from app.core.config import settings
from app.modules.resume.analyzer.parser import PDFParseError, validate_and_extract_text
from app.modules.resume.builder.graph import resume_builder_graph
from app.modules.resume.builder.state import Question, Review
from app.shared.llm import LLMError, StructuredOutputWrapper


def test_clerk_signature_and_issuer(client, monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    issuer = "https://auth.example.test"
    monkeypatch.setattr(settings, "CLERK_JWT_ISSUER", issuer)
    monkeypatch.setattr(settings, "CLERK_JWKS_URL", issuer + "/keys")
    monkeypatch.setattr(settings, "DEV_MOCK_AUTH", False)
    monkeypatch.setattr(
        security,
        "jwks",
        lambda url: SimpleNamespace(
            get_signing_key_from_jwt=lambda token: SimpleNamespace(key=key.public_key())
        ),
    )
    claims = dict(
        sub="user_clerk",
        iss=issuer,
        exp=int(datetime.now(timezone.utc).timestamp()) + 600,
        azp=settings.CORS_ORIGINS[0],
    )

    def fetch(payload):
        token = jwt.encode(payload, key, algorithm="RS256")
        return client.get("/api/v1/me", headers={"Authorization": "Bearer " + token})

    assert fetch(claims).json()["id"] == "user_clerk"
    for invalid in (dict(iss="https://other.test"), dict(exp=1), dict(azp="https://other.test")):
        assert fetch({**claims, **invalid}).status_code == 401
    assert fetch({k: v for k, v in claims.items() if k != "exp"}).status_code == 401


def test_encrypted_and_long_pdf(monkeypatch):
    monkeypatch.setattr(settings, "MAX_PDF_PAGES", 1)
    with pymupdf.open() as doc:
        doc.new_page().insert_text((72, 72), "Private resume data " * 5)
        encrypted = doc.tobytes(
            encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="student"
        )
        with pytest.raises(PDFParseError, match="Password"):
            validate_and_extract_text(encrypted, settings.max_upload_size_bytes)
        doc.new_page()
        with pytest.raises(PDFParseError, match="pages"):
            validate_and_extract_text(doc.tobytes(), settings.max_upload_size_bytes)


def test_chunked_limit_and_validation_redaction(client):
    response = client.post("/api/v1/learning/ask", content=iter([b"x" * 70000, b"x" * 70000]))
    assert response.status_code == 413
    response = client.post(
        "/api/v1/auth/register", json={"full_name": "student", "password": "secret-value" * 50}
    )
    assert response.status_code == 422
    assert "secret-value" not in response.text


def test_validation_retry_has_bound():
    class Value(BaseModel):
        number: int

    calls = []

    def bad(messages):
        calls.append(messages[-1].content)
        return AIMessage(content='{"number":"PRIVATE CONTENT"}')

    with pytest.raises(LLMError):
        StructuredOutputWrapper(SimpleNamespace(invoke=bad), Value).invoke("Count")
    assert len(calls) == 3
    assert "Correct" in calls[-1] and "PRIVATE CONTENT" not in calls[-1]


def test_builder_followups_stop_after_two(monkeypatch):
    from app.modules.resume.builder import graph

    def fake(schema, *args, **kw):
        if schema == Review:
            return Review(followup_question="One more detail?", line_order=[99])
        return Question(question="What did you study?")

    monkeypatch.setattr(graph, "ask", fake)
    state = dict(
        section="education", progress={"keywords": ["SQL"]}, answers=[], prior=[], job_title="Analyst"
    )
    for i in range(3):
        state["answers"].append("Fact " + str(i))
        result = resume_builder_graph.invoke(state)
        if i < 2:
            assert result["followup_question"] and not result.get("draft")
    assert result["draft"] == "Fact 0\nFact 1\nFact 2"


def test_all_contract_routes_are_documented(client):
    paths = client.get("/openapi.json").raise_for_status().json()["paths"]
    for path in (
        "/me",
        "/me/data",
        "/dashboard",
        "/profile",
        "/interviews",
        "/learning/ask",
        "/resumes/analyses/compare",
        "/roadmaps/{roadmap_id}/activate",
        "/roadmaps/active/adaptations",
        "/resume-builder/sessions/{session_id}/answers",
    ):
        assert "/api/v1" + path in paths
    assert not any("ingest" in name for name in paths)


def test_tavily_timeout(monkeypatch):
    from app.modules.learning.web_search import search_web_with_fallback

    monkeypatch.setattr(settings, "TAVILY_API_KEY", "test-key")
    calls = []

    def timeout(*args, **kwargs):
        calls.append(kwargs["timeout"])
        raise httpx.ReadTimeout("unavailable")

    monkeypatch.setattr(httpx, "post", timeout)
    assert search_web_with_fallback("Latest data", timeout_seconds=1.5) == []
    assert calls == [1.5, 1.5]
