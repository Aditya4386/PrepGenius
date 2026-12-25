import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.v1.endpoints import interview
from app.modules.interview import graph


@pytest.fixture
def client(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'practice.db'}")
    interview.Interview.__table__.create(engine)
    app = FastAPI()
    app.include_router(interview.router)

    def database():
        with Session(engine) as db:
            yield db

    def fake(schema, instruction, data):
        if schema == graph.Question:
            last = data["last_turn"]
            return schema(question=last["answer"] + " Why?" if last else "Explain indexing.", topic="SQL")
        if schema == graph.Review:
            return schema(strengths="Clear", next_steps="Practice indexing")
        value = 4 if "weak" in data["answer"] else 9
        return schema(intelligible="noise" not in data["answer"], correctness=1,
                      relevance=value, completeness=value, communication=value, reasoning=value,
                      feedback="Relevant", improvement="Add an example")

    monkeypatch.setattr(graph, "ask", fake)
    app.dependency_overrides[interview.get_db] = database
    app.dependency_overrides[interview.get_current_student_id] = lambda: "one"
    with TestClient(app) as test:
        yield test
    engine.dispose()


def test_mixed_and_ownership(client):
    start = client.post("/interviews", json={"role": "Developer", "count": 2})
    assert start.status_code == 201
    url = "/interviews/" + start.json()["id"]

    def submit(index, answer):
        return client.post(url + "/answers", json=dict(turn_index=index, answer=answer))

    for bad in ["", "yes", "noise noise noise"]:
        assert submit(1, bad).status_code == 422
    first = submit(1, "A weak answer").json()
    assert "A weak answer" in first["current"]["question"]
    assert "turns" not in client.get(url).json()
    assert submit(1, "A repeated answer").status_code == 409
    assert submit(2, "Another weak answer").json()["current"]["kind"] == "hr"
    assert submit(3, "A strong answer").status_code == 200
    result = client.get(url).json()
    assert result["summary"]["overall_score"] == 49.7
    assert result["summary"]["weak_topics"] == ["SQL"]
    assert [t["turn_index"] for t in result["turns"]] == [1, 2, 3]
    assert "correctness" not in result["turns"][-1]["dimensions"]
    assert submit(4, "One more answer").status_code == 409
    client.app.dependency_overrides[interview.get_current_student_id] = lambda: "two"
    assert client.get(url).status_code == 404
    assert client.get("/interviews").json() == []
    assert submit(1, "Someone else's answer").status_code == 404


def test_finish_and_retry(client, monkeypatch):
    start = client.post("/interviews", json={"role": "Analyst", "max_followups": 0})
    url = "/interviews/" + start.json()["id"]
    assert client.post(url + "/finish", json={"turn_index": 1}).status_code == 422
    body = dict(turn_index=1, answer="A weak answer")
    with monkeypatch.context() as patch:
        patch.setattr(graph, "ask", lambda *args: None)
        assert client.post(url + "/answers", json=body).status_code == 503
    assert client.post(url + "/answers", json=body).json()["current"]["number"] == 2
    assert len(client.post(url + "/finish", json={"turn_index": 2}).json()["turns"]) == 1


def test_structured_question(monkeypatch):
    import httpx
    from app.core.config import settings

    def respond(self, url, **kwargs):
        assert kwargs["json"]["temperature"] == 0
        message = {"content": '{"question":"What is a join?","topic":"SQL"}'}
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"choices": [{"message": message}]})

    monkeypatch.setattr(settings, "LLM_PROVIDER", "nvidia")
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "test")
    monkeypatch.setattr(httpx.Client, "post", respond)
    result = graph.interview_graph.invoke({"setup": {"type": "technical"}, "turns": []})
    assert result["current"]["question"] == "What is a join?"
