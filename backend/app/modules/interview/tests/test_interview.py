import json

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
    from app.db.base import Base

    Base.metadata.create_all(engine)
    app = FastAPI()
    app.include_router(interview.router)

    def database():
        with Session(engine) as db:
            yield db

    def fake(schema, instruction, data):
        if schema == graph.Question:
            last = data["last_turn"]
            return schema(
                question=last["answer"] + " Why?" if last else "Explain indexing.", topic="SQL"
            )
        if schema == graph.Review:
            return schema(strengths="Clear", next_steps="Practice indexing")
        value = 4 if "weak" in data["answer"] else 9
        return schema(
            intelligible="noise" not in data["answer"],
            correctness=1,
            relevance=value,
            completeness=value,
            communication=value,
            reasoning=value,
            feedback="Relevant",
            improvement="Add an example",
        )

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


def test_timed_voice_persists_without_affecting_grading(client, monkeypatch):
    ask = graph.ask
    prompts = []

    def capture(schema, instruction, data):
        prompts.append(json.dumps(data))
        return ask(schema, instruction, data)

    monkeypatch.setattr(graph, "ask", capture)
    start = client.post("/interviews", json={"role": "Developer", "count": 1}).json()
    url = "/interviews/" + start["id"]
    first = dict(
        turn_index=1,
        answer="A weak answer",
        speech_timing=dict(duration_ms=5000, pause_ms=500, recognized_word_count=10),
    )
    assert client.post(url + "/answers", json=first).json()["current"]["follow_up"] == 1
    follow = dict(turn_index=2, answer="A weak answer", input_mode="voice")
    completed = client.post(url + "/answers", json=follow).raise_for_status().json()
    assert completed["turns"] == client.get(url).json()["turns"]
    timed, untimed = completed["turns"]
    assert timed["input_mode"] == untimed["input_mode"] == "voice"
    assert timed["score"] == untimed["score"] == completed["summary"]["overall_score"]
    assert "speech_metrics" not in untimed
    metrics = timed["speech_metrics"]
    assert metrics["word_count_source"] == "recognized"
    assert metrics["word_count"] == 10
    assert metrics["words_per_minute"] == 120
    assert metrics["pause_percent"] == 10
    assert metrics["pause_ms"] == 500
    assert metrics["duration_ms"] == 5000
    assert metrics["feedback"]
    assert "speech_metrics" not in "".join(prompts)
    assert "input_mode" not in "".join(prompts)


def test_timing_without_pause_measurements_and_legacy_text(client):
    setup = dict(role="Analyst", count=2, max_followups=0)
    url = "/interviews/" + client.post("/interviews", json=setup).json()["id"]
    timed = dict(turn_index=1, answer="A short example here", input_mode="voice")
    timed["speech_timing"] = {"duration_ms": 2000}
    client.post(url + "/answers", json=timed).raise_for_status()
    text = dict(turn_index=2, answer="Another example here")
    first, last = client.post(url + "/answers", json=text).raise_for_status().json()["turns"]
    metrics = first["speech_metrics"]
    assert metrics["word_count_source"] == "submitted"
    assert metrics["words_per_minute"] == 120
    assert "pause_ms" not in metrics and "pause_percent" not in metrics
    assert last["input_mode"] == "text" and "speech_metrics" not in last


@pytest.mark.parametrize(
    "timing",
    [
        {"duration_ms": 0},
        {"duration_ms": True},
        {"duration_ms": 3000, "pause_ms": -1},
        {"duration_ms": 3000, "pause_ms": 3000},
        {"duration_ms": 3000, "recognized_word_count": 0},
        {"duration_ms": 3000, "raw_audio": "unwanted"},
    ],
)
def test_invalid_timing_rejected(client, timing):
    body = dict(turn_index=1, answer="A valid answer", speech_timing=timing)
    assert client.post("/interviews/missing/answers", json=body).status_code == 422


def test_timing_conflict_and_measured_zero(client):
    setup = dict(role="Analyst", count=1, max_followups=0)
    url = "/interviews/" + client.post("/interviews", json=setup).json()["id"] + "/answers"
    body = dict(turn_index=1, answer="A valid answer", speech_timing=dict(duration_ms=2000, pause_ms=0))
    assert client.post(url, json={**body, "input_mode": "text"}).status_code == 422
    metrics = client.post(url, json=body).json()["turns"][0]["speech_metrics"]
    assert metrics["pause_percent"] == 0
    assert "Try a short pause" in metrics["feedback"]


def test_structured_question(monkeypatch):
    import httpx

    from app.core.config import settings

    def respond(self, url, **kwargs):
        assert kwargs["json"]["temperature"] == 0
        message = {"content": '{"question":"What is a join?","topic":"SQL"}'}
        return httpx.Response(
            200, request=httpx.Request("POST", url), json={"choices": [{"message": message}]}
        )

    monkeypatch.setattr(settings, "LLM_PROVIDER", "nvidia")
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "test")
    monkeypatch.setattr(httpx.Client, "post", respond)
    result = graph.interview_graph.invoke({"setup": {"type": "technical"}, "turns": []})
    assert result["current"]["question"] == "What is a join?"
