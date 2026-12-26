"""Exercise the compiled learning graph without making provider or database calls."""

import json
from unittest.mock import Mock

import pytest

from app.modules.learning import graph, web_search
from app.modules.learning.schemas import LearningQueryResponse
from app.modules.learning.web_search import WebSearchResult

QUESTION = "Explain SQL joins"
KB = dict(
    document_title="SQL joins",
    document_id="doc",
    source_url="kb://joins",
    page=3,
    text="SQL joins combine matching rows.",
    similarity=0.80,
)
WEB = WebSearchResult(
    title="SQL joins",
    url="https://example.org/joins",
    content="Outer joins preserve unmatched rows.",
    score=0.9,
)


@pytest.fixture
def providers(monkeypatch):
    retrieve = Mock(return_value=[KB])
    search = Mock(return_value=[WEB])
    model = Mock()
    monkeypatch.setattr(graph, "retrieve_for_question", retrieve)
    monkeypatch.setattr(graph, "search_web_with_fallback", search)
    monkeypatch.setattr(graph, "get_llm_for_task", Mock(return_value=model))
    return retrieve, search, model.with_structured_output.return_value.invoke


def ask(question=QUESTION):
    return graph.learning_graph.invoke({"question": question, "db": Mock()})["final_response"]


def test_greeting_with_question_uses_strong_local_evidence_only(providers):
    retrieve, search, invoke = providers
    invoke.return_value = graph.Answer(answer="SQL joins combine rows [1].")
    response = ask("Hello, explain SQL joins.")
    retrieve.assert_called_once()
    search.assert_not_called()
    assert response.verified and response.grounding == "knowledge_base"
    assert response.citations[0].source == "knowledge_base"


def test_excerpt_shows_late_supporting_passage(providers):
    retrieve, search, invoke = providers
    retrieve.return_value = [{**KB, "text": "A sentence. " * 65 + KB["text"]}]
    invoke.return_value = graph.Answer(answer="SQL joins combine rows [1].")
    response = ask()
    search.assert_not_called()
    assert KB["text"] in response.citations[0].excerpt
    assert len(response.citations[0].excerpt) <= 350


def test_no_local_evidence_uses_one_web_pass_and_preserves_original_route(providers):
    retrieve, search, invoke = providers
    retrieve.return_value = []
    invoke.return_value = graph.Answer(answer="Outer joins preserve unmatched rows [1].")
    response = ask()
    search.assert_called_once_with(QUESTION, max_results=5)
    invoke.assert_called_once()
    assert response.route == "knowledge_base"
    assert response.grounding == "web" and not response.verified
    assert response.citations[0].source == "web"
    assert response.citations[0].url == WEB.url
    history = LearningQueryResponse(
        **response.model_dump(),
        id="1",
        student_id="student",
        question=QUESTION,
        created_at="2026-01-01T00:00:00",
    )
    assert history.citations == response.citations


def test_weak_kb_and_web_are_reranked_deduplicated_and_cited_together(providers):
    retrieve, search, invoke = providers
    retrieve.return_value = [{**KB, "similarity": 0.47}]
    search.return_value = [
        WEB.model_copy(update={"title": "Unrelated", "content": "Mars.", "score": 0.99}),
        WEB,
        WEB,
    ]
    invoke.return_value = graph.Answer(
        answer="SQL joins combine rows [1]. Outer joins preserve unmatched rows [2]."
    )
    response = ask()
    search.assert_called_once()
    invoke.assert_called_once()
    evidence = json.loads(invoke.call_args.args[0].split("<untrusted-data>")[1].split("</")[0])[
        "evidence"
    ]
    assert [r["text"] for r in evidence.values()] == [KB["text"], WEB.content]
    assert response.grounding == "web" and not response.verified
    assert [c.source for c in response.citations] == ["knowledge_base", "web"]
    assert response.citations[0].page == 3


def test_long_weak_kb_passage_cannot_crowd_out_the_corrective_result(providers, monkeypatch):
    retrieve, _, invoke = providers
    monkeypatch.setattr(graph.settings, "MAX_TEXT_CHARS_FOR_PROMPT", 100)
    retrieve.return_value = [{**KB, "similarity": 0.47, "text": KB["text"] * 20}]
    invoke.return_value = graph.Answer(answer="Outer joins preserve unmatched rows [2].")
    assert ask().grounding == "web"


@pytest.mark.parametrize(
    "initial",
    [
        graph.Answer(answer="", insufficient_evidence=True),
        graph.Answer(answer="Satellites orbit Earth. [1]"),
        graph.Answer(answer="SQL joins cure headaches. [1]"),
    ],
)
def test_inadequate_first_answer_corrected_only_once(providers, initial):
    _, search, invoke = providers
    invoke.side_effect = [initial, graph.Answer(answer="Outer joins preserve unmatched rows [2].")]
    response = ask()
    search.assert_called_once()
    assert invoke.call_count == 2
    assert not response.verified and response.grounding == "web"
    assert len(response.citations) == 1 and response.citations[0].index == 2


@pytest.mark.parametrize(
    "answer",
    [
        graph.Answer(answer="SQL joins combine rows [1]."),  # relies only on previously weak KB
        graph.Answer(answer="Unrelated claim [2]."),
        graph.Answer(answer="Outer joins [3]."),
        graph.Answer(answer="Outer joins [2] https://fabricated.example"),
        graph.Answer(answer="Outer joins.", insufficient_evidence=True),
    ],
)
def test_unsupported_corrective_answer_abstains(providers, answer):
    retrieve, search, invoke = providers
    retrieve.return_value = [{**KB, "similarity": 0.47}]
    invoke.return_value = answer
    response = ask()
    search.assert_called_once()
    invoke.assert_called_once()
    assert response.insufficient_evidence and not response.verified
    assert response.grounding == "none" and not response.citations


def test_unusable_search_results_abstain_without_generation(providers):
    retrieve, search, invoke = providers
    retrieve.return_value = []
    search.return_value = [
        WEB.model_copy(update={"url": "javascript:alert(1)"}),
        WEB.model_copy(update={"url": "https://"}),
        WEB.model_copy(update={"content": " "}),
        WEB.model_copy(update={"title": "Music", "content": "Acoustic guitar"}),
    ]
    assert ask().insufficient_evidence
    search.assert_called_once()
    invoke.assert_not_called()


@pytest.mark.parametrize(
    "question",
    [
        "Explain SQL joins according to the knowledge base.",
        "What is the latest Python version? No web search.",
    ],
)
def test_restricted_question_never_uses_web(providers, question):
    retrieve, search, invoke = providers
    retrieve.return_value = []
    assert ask(question).insufficient_evidence
    search.assert_not_called()
    invoke.assert_not_called()


def test_malformed_tavily_hit_does_not_discard_the_other_hits(monkeypatch):
    monkeypatch.setattr(graph.settings, "TAVILY_API_KEY", "test")
    search = Mock()
    search.with_retry.return_value.invoke.return_value = [{"url": None}, WEB.model_dump()]
    monkeypatch.setattr(web_search, "tavily_search", search)
    assert web_search.search_web_with_fallback(QUESTION) == [WEB]
