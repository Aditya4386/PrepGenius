KEYWORDS = "Extract distinct skills and tools explicitly required by this job."
QUESTIONS = {
    "education": "What degree, institution and graduation year should we include?",
    "skills": "Which tools and skills have you used, and where have you applied them?",
    "projects": "Describe one project, your contribution, the tools you used and the result.",
    "experience": "What work, internship or volunteer experience would you like to include?",
    "achievements": "What awards, certifications or other achievements would you like to include?",
    "summary": "What role are you pursuing and which strengths or achievements best support it?",
}
REVIEW = (
    "Review the supplied answers for this resume section. Only if essential details are missing, "
    "ask one short follow-up question. Otherwise return null for followup_question. "
    "If there is a next_section, set next_question to a single concrete question about that "
    "next section tailored to the job and prior answers. Otherwise set next_question to null. "
    "Return the zero-based indices of the supplied lines, most relevant to the target job first. "
    "Do not invent facts or ask for private contact details."
)
