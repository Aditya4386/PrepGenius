import logging

import httpx
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from app.core.config import settings


class WebSearchResult(BaseModel):
    title: str
    url: str
    content: str
    score: float = Field(default=0, allow_inf_nan=False)


@tool
def tavily_search(query: str, max_results: int, timeout_seconds: float) -> list:
    """Retrieve web snippets for a current-information or under-supported question."""
    response = httpx.post(
        "https://api.tavily.com/search",
        headers={"Authorization": "Bearer " + settings.TAVILY_API_KEY},
        json={"query": query, "max_results": max_results, "include_answer": False},
        timeout=timeout_seconds,
    )
    response.raise_for_status()
    return response.json()["results"]


def search_web_with_fallback(
    query: str, max_results: int = 5, timeout_seconds: float = 10
) -> list[WebSearchResult]:
    if not settings.TAVILY_API_KEY:
        return []
    try:
        results = tavily_search.with_retry(
            retry_if_exception_type=(httpx.HTTPError,), stop_after_attempt=2
        ).invoke(dict(query=query, max_results=max_results, timeout_seconds=timeout_seconds))
        if not isinstance(results, list):
            return []
        snippets = []
        for row in results[:max_results]:
            try:
                snippets.append(WebSearchResult.model_validate(row))
            except ValueError:
                # One malformed result should not suppress independent sources.
                continue
        return snippets
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        logging.getLogger(__name__).warning("Tavily unavailable (%s)", type(exc).__name__)
        return []
