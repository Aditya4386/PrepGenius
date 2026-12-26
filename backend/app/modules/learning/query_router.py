"""
query_router.py — Query routing for learning assistant.

Routes questions to knowledge_base, web search, or direct answering
based on question type and content signals.
"""

import logging
import re
from dataclasses import dataclass
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.shared.llm import LLMTask, get_llm_for_task

logger = logging.getLogger(__name__)

RouteType = Literal["knowledge_base", "web", "direct"]


class Classification(BaseModel):
    route: RouteType
    confidence: float = Field(ge=0, le=1)
    reasoning: str


@dataclass
class RouteDecision:
    route: RouteType
    confidence: float
    reasoning: str


# Rule-based signals for web search
WEB_SIGNALS = [
    r"\b(latest|recent|current|today|this year|this month)\b",
    r"\b(news|announced|released|launched|updated)\b",
    r"\b(salary|compensation|pay scale|hiring)\b",
    r"\b(202\d|2025|2026)\b",
    r"\b(version|release|v?\d+\.\d+)\b",
    r"\b(how much|what is the cost|pricing)\b",
]

# Rule-based signals for direct answers (greetings, meta)
DIRECT_SIGNALS = [
    r"(hi|hello|hey)( there)?([,\s]+how are you)?",
    r"(thanks|thank you)( for your help)?",
    r"what can you help me with|what can you do|what do you do|how can you help",
    r"bye|goodbye|see you",
]

KB_SIGNALS = [
    r"\b(react|cohort retention|vector embeddings|unit tests?|integration tests?|overfitting)\b",
    r"\b(what is|how to build|how does|explain|define|concept)\b",
    r"\b(algorithm|data structure|design pattern|architecture)\b",
    r"\b(interview|question|answer|prepare)\b",
    r"\b(tutorial|guide|learn|study|roadmap)\b",
    r"\b(rest|graphql|api|endpoint|http)\b",
    r"\b(database|sql|nosql|transaction|acid)\b",
    r"\b(garbage collection|memory management|runtime)\b",
    r"\b(dependency injection|inversion of control|di\b)\b",
    r"\b(cap theorem|distributed system|consistency|availability)\b",
    r"\b(binary search|time complexity|big o|algorithm)\b",
    r"\b(system design|scalability|load balancing|caching)\b",
    r"\b(design pattern|solid|clean code|refactor)\b",
]


def knowledge_base_only(question: str) -> bool:
    """Respect explicit requests to restrict retrieval to local study notes."""
    return bool(
        re.search(
            r"\b(according to the knowledge base|knowledge base only|no web search|"
            r"only (?:use |from )?(?:the )?(?:kb|knowledge base)|"
            r"(?:do not|don't) (?:use|search) (?:the )?web)\b",
            question,
            re.I,
        )
    )


def rule_based_route(question: str) -> Optional[RouteDecision]:
    """
    Fast rule-based routing for clear-cut cases.

    Returns None if rules are ambiguous.
    """
    question_lower = question.lower()

    if knowledge_base_only(question):
        return RouteDecision("knowledge_base", 1.0, "Explicit local-only source constraint")

    # Check for current-information signals -> web
    for pattern in WEB_SIGNALS:
        if re.search(pattern, question_lower):
            return RouteDecision(
                route="web",
                confidence=0.85,
                reasoning=f"Matched web signal pattern: {pattern}",
            )

    # A greeting followed by a study question must still retrieve evidence.
    for pattern in DIRECT_SIGNALS:
        if re.fullmatch(pattern, question_lower.strip(" \t\n\r!?,.")):
            return RouteDecision(
                route="direct",
                confidence=0.95,
                reasoning=f"Matched direct signal pattern: {pattern}",
            )

    # Check for knowledge-base signals -> knowledge_base
    for pattern in KB_SIGNALS:
        if re.search(pattern, question_lower):
            return RouteDecision(
                route="knowledge_base",
                confidence=0.8,
                reasoning=f"Matched KB signal pattern: {pattern}",
            )

    return None


def llm_classify_route(question: str) -> RouteDecision:
    """
    Use LLM to classify ambiguous questions.

    Falls back to knowledge_base if LLM fails.
    """
    try:
        llm = get_llm_for_task(LLMTask.LEARNING_QUERY_ROUTING)

        prompt = f"""Classify this student question into one of three routes:

<untrusted-question>{question}</untrusted-question>

ROUTES:
1. knowledge_base - Factual, conceptual, or educational questions answerable from curated CS/tech learning resources (algorithms, system design, interview prep, programming concepts)
2. web - Questions requiring current information: latest news, recent releases, salary trends, hiring data, version-specific features, pricing
3. direct - Simple conversational questions, greetings, or meta-questions not needing external knowledge

Return ONLY a JSON object:
{{
  "route": "knowledge_base|web|direct",
  "confidence": 0.0-1.0,
  "reasoning": "brief explanation"
}}"""

        result = llm.with_structured_output(Classification).invoke(prompt)
        return RouteDecision(**result.model_dump())
    except Exception as e:
        logger.warning("Route classification failed (%s)", type(e).__name__)
        return RouteDecision(
            route="knowledge_base",
            confidence=0.5,
            reasoning="LLM classification failed, defaulting to knowledge_base",
        )


def route_query(question: str) -> RouteDecision:
    """
    Main routing function: rule-based first, then LLM for ambiguous cases.

    Returns RouteDecision with route, confidence, and reasoning.
    """
    # Rule-based fast path
    rule_decision = rule_based_route(question)
    if rule_decision and rule_decision.confidence >= 0.8:
        return rule_decision

    # LLM classification for ambiguous cases
    llm_decision = llm_classify_route(question)

    # If rule-based gave a weak signal, combine with LLM
    if rule_decision:
        # Weighted combination
        if rule_decision.route == llm_decision.route:
            return RouteDecision(
                route=llm_decision.route,
                confidence=min(0.95, (rule_decision.confidence + llm_decision.confidence) / 2 + 0.1),
                reasoning=f"Rule + LLM agreement: {rule_decision.reasoning}; {llm_decision.reasoning}",
            )
        else:
            # Disagreement - trust LLM more for nuanced cases
            return RouteDecision(
                route=llm_decision.route,
                confidence=llm_decision.confidence * 0.9,
                reasoning=f"Rule/LLM disagreement. LLM: {llm_decision.reasoning}. Rule: {rule_decision.reasoning}",
            )

    return llm_decision
