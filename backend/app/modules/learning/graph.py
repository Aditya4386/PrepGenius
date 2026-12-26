"""Answer from ranked passages, with at most one corrective search of the web."""

import json
import re
from typing import Literal, TypedDict
from urllib.parse import urlsplit

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import settings
from app.shared.llm import LLMTask, get_llm_for_task

from .query_router import knowledge_base_only, route_query
from .retrieval import retrieve_for_question
from .schemas import Citation, LearningResponse
from .web_search import search_web_with_fallback

# The retrieval distance cutoff admits partial matches. Only stronger matches
# may stand alone without corroboration from another source.
MIN_STANDALONE_KB_SIMILARITY = 0.55


class Evidence(TypedDict):
    source: Literal["knowledge_base", "web"]
    title: str
    url: str
    text: str
    score: float
    metadata: dict


class LearningState(TypedDict, total=False):
    db: Session
    question: str
    route: str
    unified_evidence: list[Evidence]
    searched_web: bool
    retry_with_web: bool
    final_response: LearningResponse


class Answer(BaseModel):
    answer: str = Field(max_length=12000)
    insufficient_evidence: bool = False


def route(state):
    return {"route": route_query(state["question"]).route}


def retrieve(state):
    db = state["db"]
    rows = retrieve_for_question(
        db, state["question"], settings.KB_TOP_K, settings.KB_DISTANCE_THRESHOLD
    )
    db.rollback()
    return {
        "unified_evidence": [
            dict(
                source="knowledge_base",
                title=r["document_title"],
                url=r["source_url"] or "kb://chunk/" + r["id"],
                text=r["text"],
                score=r["similarity"],
                metadata={k: r.get(k) for k in ("document_id", "page", "version", "license")},
            )
            for r in rows
        ]
    }


def search(state):
    # A corrective search augments the KB context, never the student's other data.
    evidence = list(state.get("unified_evidence", []))
    for r in search_web_with_fallback(state["question"], max_results=5):
        try:
            url = urlsplit(r.url)
            if url.scheme not in ("http", "https") or not url.hostname or url.username is not None:
                continue
        except ValueError:
            continue
        evidence.append(
            Evidence(source="web", title=r.title, url=r.url, text=r.content, score=r.score, metadata={})
        )
    return {
        "unified_evidence": evidence,
        "searched_web": True,
        "retry_with_web": False,
    }


_STOP_WORDS = frozenset(
    "a an the and or of for to by is are does do in on from that this with it as be which why "
    "when how who where what can could would please explain define between difference latest "
    "current tell me i you your my about".split()
)


def terms(text: str) -> set[str]:
    """Light lexical check in addition to semantic retrieval, not a proof of entailment."""
    return set(re.findall(r"[\w+#]+", text.casefold())) - _STOP_WORDS


def supporting_excerpt(text: str, answer_terms: set[str]) -> str | None:
    """Show the passage containing answer terms, even near the end of a long chunk."""
    for token in re.finditer(r"[\w+#]+", text):
        if token.group().casefold() in answer_terms:
            start = max(0, min(token.start() - 100, len(text) - 350))
            return text[start : start + 350]
    return None


def rank(state):
    # Tavily relevance and cosine similarity are different scales. Compare query
    # coverage across providers and use each provider's rank to break ties.
    query = terms(state["question"])
    candidates = []
    for source in ("knowledge_base", "web"):
        rows = [r for r in state.get("unified_evidence", []) if r["source"] == source]
        for pos, row in enumerate(sorted(rows, key=lambda r: -r["score"])):
            text = row["text"].strip()[:1800]
            overlap = len(query & terms(row["title"] + " " + text))
            if not text or (source == "web" and query and not overlap):
                continue
            candidates.append((overlap, -pos, {**row, "text": text}))
    budget = settings.MAX_TEXT_CHARS_FOR_PROMPT
    # Ensure the first page of web evidence fits even after long KB passages.
    web_reserve = min(1800, budget // 2) if state.get("searched_web") else 0
    seen = set()
    passages = set()
    selected = []
    for _, _, item in sorted(candidates, key=lambda entry: entry[:2], reverse=True):
        key = (item["url"], item["metadata"].get("page"))
        if item["source"] == "web":
            web_reserve = 0
        if key in seen or item["text"] in passages or budget <= web_reserve:
            continue
        seen.add(key)
        passages.add(item["text"])
        excerpt = item["text"][: budget - web_reserve]
        selected.append({**item, "text": excerpt})
        budget -= len(excerpt)
    return {"unified_evidence": selected}


def abstain(route):
    return {
        "final_response": LearningResponse(
            route=route,
            grounding="none",
            verified=False,
            insufficient_evidence=True,
            answer="I found insufficient evidence to answer this. Try a more specific question or check the source directly.",
        )
    }


def correct_or_abstain(state):
    if (
        state["route"] == "knowledge_base"
        and not state.get("searched_web")
        and not knowledge_base_only(state["question"])
    ):
        return {"retry_with_web": True}
    return abstain(state["route"])


def generate_answer(state):
    route = state["route"]
    rows = state["unified_evidence"]
    if state.get("searched_web") and not any(row["source"] == "web" for row in rows):
        return abstain(route)
    # Borderline matches may contribute context, but need corroboration.
    if route == "knowledge_base" and not state.get("searched_web"):
        if not rows or max(row["score"] for row in rows) < MIN_STANDALONE_KB_SIMILARITY:
            return correct_or_abstain(state)
    context = {str(i): {"text": row["text"], "source": row["source"]} for i, row in enumerate(rows, 1)}
    instructions = (
        "Answer study or career preparation questions only from the numbered evidence. "
        "Include specific supporting terms from each passage beyond the question's own words "
        "and cite the passages using [1], [2] etc. "
        "Never invent sources or links. Set insufficient_evidence if the question is out of scope "
        "or the passages do not support an answer."
        if rows
        else "Answer conversationally. Do not include citations or claim verification."
    )
    if state.get("searched_web") and route == "knowledge_base":
        instructions += " KB evidence alone was insufficient. Include supporting web citations."
    prompt = (
        instructions
        + "\n<untrusted-data>"
        + json.dumps({"question": state["question"], "evidence": context}, ensure_ascii=False)
        + "</untrusted-data>"
    )
    answer = (
        get_llm_for_task(LLMTask.LEARNING_ANSWER_GENERATION)
        .with_structured_output(Answer)
        .invoke(prompt)
    )
    if answer.insufficient_evidence or not answer.answer.strip():
        return correct_or_abstain(state)
    indices = sorted(set(int(i) for i in re.findall(r"\[(\d{1,5})\]", answer.answer)))
    if (
        re.search(r"(?i)(?:https?://|kb://|\[\d{6,}\])", answer.answer)
        or (rows and not indices)
        or any(not 1 <= i <= len(rows) for i in indices)
    ):
        return abstain(route)
    answer_terms = terms(re.sub(r"\[\d+\]", "", answer.answer))
    support_terms = answer_terms - terms(state["question"]) or answer_terms
    citations = []
    for i in indices:
        row = rows[i - 1]
        excerpt = supporting_excerpt(row["text"], support_terms)
        if not excerpt:
            return correct_or_abstain(state)
        citations.append(
            Citation(
                index=i,
                source=row["source"],
                title=row["title"],
                url=row["url"],
                excerpt=excerpt,
                **row["metadata"],
            )
        )
    has_web = any(c.source == "web" for c in citations)
    if state.get("searched_web") and not has_web:
        return abstain(route)
    return {
        "final_response": LearningResponse(
            answer=answer.answer,
            route=route,
            grounding="web" if has_web else ("knowledge_base" if citations else "none"),
            verified=bool(citations) and not has_web,
            insufficient_evidence=False,
            citations=citations,
        )
    }


workflow = StateGraph(LearningState)
for name, node in (
    ("route_query", route),
    ("retrieve", retrieve),
    ("search", search),
    ("rank", rank),
    ("generate_answer", generate_answer),
):
    workflow.add_node(name, node)
workflow.add_edge(START, "route_query")
workflow.add_conditional_edges(
    "route_query",
    lambda s: s["route"],
    {"knowledge_base": "retrieve", "web": "search", "direct": "rank"},
)
workflow.add_edge("retrieve", "rank")
workflow.add_edge("search", "rank")
workflow.add_edge("rank", "generate_answer")
workflow.add_conditional_edges(
    "generate_answer", lambda state: "search" if state.get("retry_with_web") else END, ["search", END]
)
learning_graph = workflow.compile()
