"""Opt-in provider evaluation. Only the bundled public practice questions are sent."""

import argparse
import asyncio
import json
from time import perf_counter

from app.core.config import settings
from app.db.session import SessionLocal, register_models
from app.graphs.supervisor import run_workflow
from app.modules.learning.eval_questions import EVAL_QUESTIONS
from app.modules.learning.graph import Answer
from app.shared.llm import LLMTask, get_llm_for_task


def judge_metrics():
    from deepeval.metrics import ContextualRelevancyMetric, FaithfulnessMetric
    from deepeval.models import DeepEvalBaseLLM

    class Judge(DeepEvalBaseLLM):
        def get_model_name(self):
            return (
                settings.GROQ_MODEL if settings.LLM_PROVIDER == "groq" else settings.NVIDIA_DEFAULT_MODEL
            )

        def load_model(self):
            return get_llm_for_task(LLMTask.LEARNING_ANSWER_GENERATION)

        def generate(self, prompt, schema=None, **kwargs):
            if schema:
                return self.model.with_structured_output(schema).invoke(prompt)
            return self.model.invoke(prompt).content

        async def a_generate(self, prompt, schema=None, **kwargs):
            return await asyncio.to_thread(self.generate, prompt, schema, **kwargs)

    judge = Judge()
    return [
        metric(model=judge, async_mode=False)
        for metric in (FaithfulnessMetric, ContextualRelevancyMetric)
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--deepeval", action="store_true", help="Make extra model calls for faithfulness and relevance"
    )
    args = parser.parse_args()
    metrics = judge_metrics() if args.deepeval else []
    register_models()
    with SessionLocal() as db:
        for sample in EVAL_QUESTIONS:
            if sample.expected_route != "knowledge_base":
                continue
            start = perf_counter()
            item = {"id": sample.id}
            try:
                state = run_workflow(
                    "learning_ask", "evaluation", {"db": db, "question": sample.question}
                )
                response = state["final_response"]
                context = [e["text"] for e in state["unified_evidence"]]
                expected = {s["url"] for s in sample.expected_sources}
                item.update(
                    seconds=round(perf_counter() - start, 3),
                    answer=response.answer,
                    model=state["model"],
                    correct_abstention=sample.expects_insufficient_evidence
                    == response.insufficient_evidence,
                    expected_source_retrieved=bool(
                        expected.intersection(e["url"] for e in state["unified_evidence"])
                    ),
                    expected_source_cited=bool(expected.intersection(c.url for c in response.citations)),
                )
                direct = (
                    get_llm_for_task(LLMTask.LEARNING_ANSWER_GENERATION)
                    .with_structured_output(Answer)
                    .invoke("Answer this study question without external evidence: " + sample.question)
                )
                item["direct"] = direct.answer
                for name, answer in (("direct", direct.answer), ("rag", response.answer)):
                    item[name + "_keyword_hits"] = sum(
                        k.lower() in answer.lower() for k in sample.required_keywords
                    )
                if metrics and context and not response.insufficient_evidence:
                    from deepeval.test_case import LLMTestCase

                    case = LLMTestCase(
                        input=sample.question, actual_output=response.answer, retrieval_context=context
                    )
                    for metric in metrics:
                        metric.measure(case)
                        item[metric.__class__.__name__] = metric.score
            except Exception as exc:
                db.rollback()
                item["failure"] = type(exc).__name__
            print(json.dumps(item), flush=True)


if __name__ == "__main__":
    main()
