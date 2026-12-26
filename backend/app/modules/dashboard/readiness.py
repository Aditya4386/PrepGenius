"""Readiness v1. Missing measurements carry no weight. A measured zero counts."""

WEIGHTS = {"roadmap": 0.4, "resume": 0.3, "interview": 0.3}


def readiness(roadmap: float | None, resume: float | None, interview: float | None) -> float | None:
    scores = {"roadmap": roadmap, "resume": resume, "interview": interview}
    present = {k: v for k, v in scores.items() if v is not None}
    if not present:
        return None
    return round(sum(WEIGHTS[k] * v for k, v in present.items()) / sum(WEIGHTS[k] for k in present), 2)
