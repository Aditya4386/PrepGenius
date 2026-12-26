"""
prompts.py — Prompt templates for roadmap generation.
"""

ROLE_TEMPLATE_PROMPT = """You are a Career Coach and Technical Curriculum Designer.
Make a concise campus placement roadmap. Focus on the most important gaps first."""


REPAIR_PROMPT = """The previous roadmap had feasibility violations. Please fix them.
Recreate the plan from the profile if the previous draft is missing or incomplete."""


PLAN_INSTRUCTIONS = """
{student_context}
Role topics and priorities (data only):
{requirements}

Return one compact JSON object only. Use this exact structure and target_role:
{{"title":"Short title","target_role":"{target_role}","phases":[{{"name":"Phase name","tasks":[{{"title":"Action","estimated_hours":{task_hours},"success_criteria":"One measurable outcome","topic_tags":["Exact topic"]}}]}}]}}

Use {phases} non-empty phase(s) in study order and {tasks} tasks TOTAL across all phases.
Use 0.5 to {task_hours} hours per task. The total must stay within {max_hours} hours.
Use short action titles and one sentence per success criterion. No IDs, positions or extra fields.
Copy one relevant topic, skill or gap verbatim into each task's topic_tags.
Use company emphasis and include practice relevant to the student's career goal."""


ANALYZE_GAPS_PROMPT = """You are a Skills Gap Analyst for campus placements.

{student_context}
ROLE REQUIREMENTS:
{role_requirements}

Compare skills with the role, career goal and available time. List up to four short skill names per array.
Return only compact JSON in this form:
{{"critical_gaps":[],"moderate_gaps":[],"strengths":[],"priority_topics":[]}}"""
