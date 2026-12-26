import json
from pathlib import Path

TEMPLATE_DIR = Path(__file__).parent / "role_templates"
ROLE_FILES = {
    "Backend Developer": "backend_developer.json",
    "Full-Stack Developer": "full_stack_developer.json",
    "Data Analyst": "data_analyst.json",
    "AI/ML Engineer": "ai_ml_engineer.json",
}

SPECIALIZATIONS = json.loads((TEMPLATE_DIR / "specializations.json").read_text(encoding="utf-8"))
COMPANY_ADJUSTMENTS = {
    "product": {
        "emphasis": ["User needs", "Design trade-offs", "Measuring impact"],
        "additional_topics": ["Product case study", "Quality at scale"],
    },
    "service": {
        "emphasis": ["Client requirements", "Communication", "Delivery planning"],
        "additional_topics": ["Aptitude", "Client handover"],
    },
    "startup": {
        "emphasis": ["Rapid prototyping", "Project ownership", "Resource constraints"],
        "additional_topics": ["Portfolio project", "Feedback-driven iteration"],
    },
}


def role_template(role, company_type):
    if role in ROLE_FILES:
        template = json.loads((TEMPLATE_DIR / ROLE_FILES[role]).read_text(encoding="utf-8"))
    else:
        # Interviews also allow free-text job titles outside the profile enum.
        spec = SPECIALIZATIONS.get(role, {})
        template = {
            "role": role,
            "core_topics": list(spec.get("core_topics", [role])),
            "skills": [{"name": name} for name in spec.get("skills", [])],
            "interview_topics": list(spec.get("interview_topics", [role])),
        }
    adjustments = template.pop("company_type_adjustments", COMPANY_ADJUSTMENTS)
    selected = adjustments[company_type or "product"]
    return {
        **template,
        "company_emphasis": list(selected["emphasis"]),
        "additional_topics": list(selected["additional_topics"]),
    }
