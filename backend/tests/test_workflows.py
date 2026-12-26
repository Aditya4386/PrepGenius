"""Offline acceptance journeys. Substitute external inference, keep graphs and SQL real."""

import json
from unittest.mock import MagicMock

import httpx
import pymupdf
import pytest

from app.core.config import Settings, settings
from app.modules.dashboard.models import Activity, ScoreSnapshot
from app.modules.dashboard.readiness import readiness
from app.modules.interview.models import Interview, InterviewTurn
from app.modules.learning import graph as learning
from app.modules.learning.web_search import WebSearchResult
from app.modules.resume.analyzer.redaction import redact
from app.modules.resume.builder.state import SECTIONS
from app.modules.resume.models import ResumeAnalysis, ResumeBuilderSession
from app.modules.roadmap.models import RoadmapTask

API = "/api/v1"
OTHER = {"Authorization": "Bearer mock_other"}
PROFILE = {
    "target_role": "Backend Developer",
    "company_type": "product",
    "skills": [{"name": "Python"}],
    "weekly_study_hours": 5,
}


@pytest.fixture
def provider(monkeypatch):
    calls = []
    original = httpx.Client.post

    def fake(self, url, **kwargs):
        if isinstance(self, httpx.Client) and not str(url).endswith("/chat/completions"):
            return original(self, url, **kwargs)
        payload = kwargs["json"]
        text = payload["messages"][-1]["content"]
        calls.append(text)
        task = dict(
            title="Practice SQL",
            topic_tags=["SQL"],
            success_criteria="Write five joins",
            estimated_hours=2,
        )
        if "Skills Gap Analyst" in text:
            data = {"critical_gaps": ["SQL"]}
        elif "Career Coach and Technical Curriculum Designer" in text:
            data = dict(
                title="Prepare",
                target_role="Backend Developer",
                phases=[dict(name="Core", tasks=[task])],
            )
        else:
            schema = json.loads(payload["messages"][0]["content"].split("schema:\n")[-1])["title"]
            data = {
                "Question": {"question": "Explain joins.", "topic": "SQL"},
                "Evaluation": dict(
                    intelligible=True,
                    correctness=4,
                    relevance=4,
                    completeness=4,
                    communication=4,
                    reasoning=4,
                    feedback="Missing detail",
                    improvement="Include an example",
                ),
                "Review": dict(strengths="Clear", next_steps="Review joins", line_order=[0]),
                "Proposal": {"tasks": [task]},
                "SectionAnalysisBatch": dict(
                    section_analysis=[dict(section_name="Skills", is_present=True, score=42)]
                ),
                "JobMatchResult": dict(
                    job_match_score=50, job_match_analysis={"missing_skills": ["SQL"]}
                ),
                "SynthesisResult": dict(
                    improved_text="Invented employer and metrics", recommendations=[]
                ),
                "Keywords": {"keywords": ["Python", "SQL"]},
                "Answer": {"answer": "A join combines records. [1]"},
            }[schema]
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"choices": [{"message": {"content": json.dumps(data)}}]},
        )

    monkeypatch.setattr(httpx.Client, "post", fake)
    return calls


def test_readiness():
    assert readiness(None, None, None) is None
    assert readiness(None, 0, None) == 0
    assert readiness(100, 0, None) == 57.14
    assert readiness(50, 70, 80) == 65


def test_me_dashboard_roadmap_interview_adaptation_and_deletion(client, provider, db_session):
    client.headers.update({"Authorization": "Bearer mock_journey"})
    assert client.get(API + "/me").json()["id"] == "mock_journey"
    assert client.get(API + "/dashboard").json()["readiness"] is None
    client.put(API + "/profile", json=PROFILE).raise_for_status()
    url = API + "/roadmaps"
    plan = client.post(url).raise_for_status().json()
    key = plan["id"]
    task = plan["phases"][0]["tasks"][0]["id"]
    assert client.get(API + "/dashboard").json()["readiness"] == 0
    client.patch(url + "/tasks/" + task, json={"status": "completed"}).raise_for_status()
    assert client.get(API + "/dashboard").json()["readiness"] == 100
    second = client.post(url, json={"force_regenerate": True}).raise_for_status().json()
    assert second["version"] == 2
    assert client.get(url + "/" + key, headers=OTHER).status_code == 404
    assert client.post(url + "/" + key + "/activate", headers=OTHER).status_code == 404
    client.post(url + "/" + key + "/activate").raise_for_status()
    assert len([r for r in client.get(url).json() if r["is_active"]]) == 1
    interview = (
        client.post(
            API + "/interviews", json=dict(role=PROFILE["target_role"], count=1, max_followups=0)
        )
        .raise_for_status()
        .json()
    )
    result = (
        client.post(
            API + "/interviews/" + interview["id"] + "/answers",
            json=dict(turn_index=1, input_mode="voice", answer="They combine related rows."),
        )
        .raise_for_status()
        .json()
    )
    assert result["summary"]["topic_scores"] == {"SQL": 40}
    assert db_session.query(InterviewTurn).one().payload["input_mode"] == "voice"
    adapt = url + "/active/adaptations"
    source = dict(source_type="interview", source_id=interview["id"])
    assert client.post(adapt, json={**source, "proposed_tasks": [{}]}).status_code == 422
    item = client.post(adapt, json=source).raise_for_status().json()
    assert db_session.query(RoadmapTask).count() == 2
    apply = url + "/adaptations/" + item["id"] + "/apply"
    assert client.post(apply, headers=OTHER).status_code == 404
    client.post(apply).raise_for_status()
    assert client.post(apply).status_code == 409
    dashboard = client.get(API + "/dashboard").json()
    assert dashboard["completed_tasks"] == dashboard["pending_tasks"] == 1
    assert dashboard["readiness"] == readiness(50, None, 40)
    assert dashboard["components_included"] == 2 and dashboard["last_updated"]
    assert db_session.query(ScoreSnapshot).count() >= 6
    assert client.get(API + "/dashboard", headers=OTHER).json()["components_included"] == 0
    assert client.delete(API + "/me/data", headers=OTHER).status_code == 204
    assert client.get(API + "/dashboard").json() == dashboard
    assert client.delete(API + "/me/data").status_code == 204
    assert client.get(API + "/dashboard").json()["readiness"] is None
    for model in (RoadmapTask, InterviewTurn, Interview, Activity, ScoreSnapshot):
        assert not db_session.query(model).count()


def test_resume_builder_full_journey(client, provider, db_session):
    client.headers.update({"Authorization": "Bearer mock_builder"})
    base = API + "/resume-builder/sessions"
    data = dict(job_title="Backend Developer", job_description="Python and SQL")
    row = client.post(base, json=data).raise_for_status().json()
    url = base + "/" + row["id"]
    assert client.get(url, headers=OTHER).status_code == 404
    assert client.post(url + "/sections/contact/approve", json={"content": "Test"}).status_code == 409
    for section in SECTIONS:
        current = client.get(url).raise_for_status().json()
        assert current["current_section"] == section and current["question"]
        text = (
            "Jane Doe\njane@college.edu\n+91 9898989898\n123 Grove Street, Mumbai"
            if section == "contact"
            else "Built Python tools for " + section
        )
        result = (
            client.post(url + "/answers", json={"answer": text, "section": section})
            .raise_for_status()
            .json()
        )
        assert text in result["draft"] and not result["needs_followup"]
        client.post(url + "/sections/" + section + "/approve", json={"content": text}).raise_for_status()
    final = client.get(url).json()
    assert final["status"] == "completed" and final["keyword_coverage"]["coverage_percentage"] == 50
    assert client.post(url + "/export", headers=OTHER).status_code == 404
    pdf = client.post(url + "/export").raise_for_status().content
    assert pdf.startswith(b"%PDF")
    result = client.post(url + "/analyze").raise_for_status().json()
    assert "Invented" not in result["improved_content"]["text"]
    for pii in ("jane@college.edu", "9898989898", "Grove Street"):
        assert pii not in str(provider)
        assert pii not in db_session.query(ResumeAnalysis).one().extracted_text
    second = (
        client.post(API + "/resumes/analyze", files={"resume": ("resume.pdf", pdf, "application/pdf")})
        .raise_for_status()
        .json()
    )
    history = API + "/resumes/analyses"
    assert len(client.get(history).json()) == 2
    path = history + "/" + result["id"]
    params = {"a": result["id"], "b": second["id"]}
    assert client.get(history + "/compare", params=params, headers=OTHER).status_code == 404
    comparison = client.get(history + "/compare", params=params).raise_for_status().json()
    assert comparison["score_delta"] == second["overall_score"] - result["overall_score"]
    assert client.get(path, headers=OTHER).status_code == 404
    edit = {"text": "Education\nDegree <b> & projects"}
    assert client.put(path + "/improved-content", json=edit, headers=OTHER).status_code == 404
    client.put(path + "/improved-content", json=edit).raise_for_status()
    assert client.get(path).json()["improved_content"] == edit
    response = client.post(path + "/export").raise_for_status()
    with pymupdf.open(stream=response.content, filetype="pdf") as doc:
        assert "Degree <b> & projects" in doc[0].get_text()
    client.put(API + "/profile", json=PROFILE).raise_for_status()
    client.post(API + "/roadmaps").raise_for_status()
    proposal = {"source_type": "resume", "source_id": result["id"]}
    assert client.post(API + "/roadmaps/active/adaptations", json=proposal).status_code == 200
    client.delete(API + "/me/data").raise_for_status()
    assert not db_session.query(ResumeAnalysis).count()
    assert not db_session.query(ResumeBuilderSession).count()


def test_evidence_history_and_abstention(client, provider, monkeypatch):
    client.headers.update({"Authorization": "Bearer mock_learning"})
    row = dict(
        document_title="Joins",
        source_url="kb://sql",
        document_id="a",
        version="2",
        page=4,
        similarity=0.91,
        text="A join combines records.",
    )
    monkeypatch.setattr(learning, "retrieve_for_question", lambda *a: [row, row])

    def ask(question):
        return client.post(API + "/learning/ask", json={"question": question}).raise_for_status().json()

    result = ask("What is a SQL join?")
    assert result["verified"] and len(result["citations"]) == 1
    assert result["citations"][0]["page"] == 4
    assert result["citations"][0]["document_id"] == "a"
    monkeypatch.setattr(learning, "retrieve_for_question", lambda *a: [])
    assert ask("Explain queues")["insufficient_evidence"]
    assert ask("Latest Python version")["insufficient_evidence"]
    monkeypatch.setattr(
        learning,
        "search_web_with_fallback",
        lambda *a, **kw: [
            WebSearchResult(title="Joins", url="https://example.org/joins", content=row["text"])
        ],
    )
    web = ask("Latest changes to SQL joins")
    assert web["grounding"] == "web" and not web["verified"]
    llm = MagicMock()
    monkeypatch.setattr(learning, "get_llm_for_task", lambda *a: llm)
    llm.with_structured_output.return_value.invoke.return_value = learning.Answer(answer="Wrong [2]")
    assert ask("Latest changes to SQL joins")["insufficient_evidence"]
    llm.with_structured_output.return_value.invoke.return_value = learning.Answer(answer="Hi!")
    direct = ask("Hello")
    assert direct["grounding"] == "none" and not direct["verified"]
    history = API + "/learning/history"
    data = client.get(history + "?limit=1").json()
    assert data["total"] == 6 and len(data["queries"]) == 1
    assert client.get(history + "/" + data["queries"][0]["id"], headers=OTHER).status_code == 404
    assert client.get(API + "/dashboard").json()["readiness"] is None
    client.delete(API + "/me/data").raise_for_status()
    assert client.get(history).json()["total"] == 0


def test_production_rejects_mock_auth():
    with pytest.raises(ValueError):
        Settings(ENVIRONMENT="production", DEV_MOCK_AUTH=True)


def test_bearer_required(client, monkeypatch):
    monkeypatch.setattr(settings, "DEV_MOCK_AUTH", False)
    for path in (
        "/me",
        "/dashboard",
        "/learning/history",
        "/profile",
        "/interviews",
        "/roadmaps",
        "/resumes/analyses",
    ):
        assert client.get(API + path).status_code == 401
    assert client.get(API + "/me", headers={"Authorization": "Bearer std_fake"}).status_code == 401


def test_rate_limit_is_per_user(client, provider, monkeypatch):
    monkeypatch.setattr(settings, "AI_PER_MINUTE", 1)

    def start(user):
        return client.post(
            API + "/interviews",
            json={"role": "Developer"},
            headers={"Authorization": "Bearer mock_" + user},
        )

    assert start("limited").status_code == 201
    assert start("limited").status_code == 429
    assert start("unlimited").status_code == 201


def test_redaction():
    assert (
        redact("dev+work@example.org | (555) 123-4567\nAddress: 18 Main Rd, Toronto")
        == "[email] | [phone]\n[address]"
    )


def test_last_three_completed_only(client, db_session):
    from datetime import datetime

    student = client.get(API + "/me").json()["id"]
    for i, score in enumerate([100, 30, 40, 50], 1):
        db_session.add(
            Interview(
                student_id=student,
                setup={},
                summary={"overall_score": score},
                ended_at=datetime(2024, 1, i),
            )
        )
    db_session.add(Interview(student_id=student, setup={}))
    db_session.commit()
    dashboard = client.get(API + "/dashboard").raise_for_status().json()
    assert dashboard["readiness"] == 40
    assert [i["score"] for i in dashboard["interview_history"]] == [50, 40, 30, 100]
