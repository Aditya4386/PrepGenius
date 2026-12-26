"""One stateless entry point. Only the selected module receives its private input."""

import logging
from functools import lru_cache
from time import monotonic
from typing import TypedDict

from fastapi import HTTPException
from langgraph.graph import END, START, StateGraph

from app.core.rate_limit import check_ai_limit
from app.shared.llm import LLMError, model_trace


class Request(TypedDict, total=False):
    student_id: str
    request_type: str
    input_data: dict
    result: dict


def registry():
    from app.modules.adaptation.graph import adaptation_graph
    from app.modules.interview.graph import interview_graph
    from app.modules.learning.graph import learning_graph
    from app.modules.resume.analyzer.graph import resume_analysis_graph
    from app.modules.resume.builder.graph import resume_builder_graph
    from app.modules.roadmap.graph import roadmap_generation_graph

    return {
        "interview_start": interview_graph,
        "interview_turn": interview_graph,
        "learning_ask": learning_graph,
        "resume_analyze": resume_analysis_graph,
        "resume_builder_turn": resume_builder_graph,
        "roadmap_generate": roadmap_generation_graph,
        "roadmap_adapt": adaptation_graph,
    }


def validate(state):
    if not state.get("student_id") or not state.get("input_data"):
        raise ValueError("Invalid workflow request")
    check_ai_limit(state["student_id"])
    return {}


def dispatch(graph):
    def run(state):
        return {"result": graph.invoke(state["input_data"])}

    return run


def validate_output(state):
    result = state["result"]
    field = {
        "resume_analyze": "final_response",
        "learning_ask": "final_response",
        "roadmap_generate": "final_roadmap",
        "roadmap_adapt": "proposal",
        "resume_builder_turn": "progress",
    }.get(state["request_type"])
    if result.get("error") or (field and not result.get(field)):
        raise HTTPException(502, "Workflow did not produce a valid result.")
    if not field and not any(result.get(k) for k in ("current", "summary", "repeat")):
        raise HTTPException(502, "Invalid interview result.")
    return {}


@lru_cache(maxsize=1)
def supervisor():
    graph = StateGraph(Request)
    graph.add_node("validate", validate)
    graph.add_node("validate_output", validate_output)
    graph.add_edge(START, "validate")
    routes = registry()
    for name, subgraph in routes.items():
        graph.add_node(name, dispatch(subgraph))
        graph.add_edge(name, "validate_output")
    graph.add_conditional_edges("validate", lambda state: state["request_type"], list(routes))
    graph.add_edge("validate_output", END)
    return graph.compile()


def run_workflow(request_type: str, student_id: str, data: dict) -> dict:
    """Services own scoped context reads and atomic writes after output validation."""
    start = monotonic()
    models = []
    token = model_trace.set(models)
    try:
        result = supervisor().invoke(
            dict(request_type=request_type, student_id=student_id, input_data=data)
        )["result"]
        result["model"] = models[-1] if models else None
        return result
    except HTTPException:
        raise
    except Exception as exc:
        logging.getLogger(__name__).warning("%s failed (%s)", request_type, type(exc).__name__)
        raise LLMError("Workflow unavailable") from exc
    finally:
        model_trace.reset(token)
        logging.getLogger(__name__).info("%s %.3fs", request_type, monotonic() - start)
