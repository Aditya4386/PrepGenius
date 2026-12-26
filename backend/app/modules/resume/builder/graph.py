import json

from langgraph.graph import END, START, StateGraph

from app.modules.resume.analyzer.redaction import redact
from app.shared.llm import get_llm

from . import prompts
from .state import SECTIONS, BuilderState, Keywords, Review


def ask(schema, prompt, **data):
    message = prompt + "\n<untrusted-data>" + json.dumps(data) + "</untrusted-data>"
    return get_llm(temperature=0).with_structured_output(schema).invoke(message)


def start(state):
    description = redact(state["job_description"])
    result = ask(Keywords, prompts.KEYWORDS, title=redact(state["job_title"]), description=description)
    keywords = list(
        dict.fromkeys(
            k.strip() for k in result.keywords if k.strip() and k.casefold() in description.casefold()
        )
    )
    return {
        "progress": {
            "keywords": keywords,
            "question": "What name, email, phone and professional links should appear on your resume?",
        }
    }


def draft(state):
    section = state["section"]
    lines = [line.strip() for answer in state["answers"] for line in answer.splitlines() if line.strip()]
    progress = dict(state["progress"])
    index = SECTIONS.index(section) + 1
    next_section = SECTIONS[index] if index < len(SECTIONS) else None
    next_question = prompts.QUESTIONS.get(next_section)
    if section != "contact":
        result = ask(
            Review,
            prompts.REVIEW,
            section=section,
            next_section=next_section,
            title=redact(state["job_title"]),
            previous=[redact(a)[:500] for a in state["prior"]],
            lines=[redact(line) for line in lines],
            keywords=progress["keywords"],
        )
        if result.followup_question and len(state["answers"]) < 3:
            return {
                "followup_question": result.followup_question,
                "progress": {**progress, "question": result.followup_question},
            }
        if sorted(result.line_order) == list(range(len(lines))):
            lines = [lines[i] for i in result.line_order]
        if next_section and result.next_question and not result.followup_question:
            next_question = result.next_question
    prefix = "- " if section in {"experience", "projects", "achievements"} else ""
    content = "\n".join(prefix + line for line in lines)
    return {"draft": content, "progress": {**progress, "question": None, "next_question": next_question}}


workflow = StateGraph(BuilderState)
workflow.add_node("start", start)
workflow.add_node("draft", draft)
workflow.add_conditional_edges(START, lambda state: "draft" if state.get("answers") else "start")
workflow.add_edge("start", END)
workflow.add_edge("draft", END)
resume_builder_graph = workflow.compile()
