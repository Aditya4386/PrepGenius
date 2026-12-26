from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile

from app.core.config import settings
from app.core.security import Database, StudentId
from app.modules.dashboard.service import record
from app.modules.resume.analyzer import service as analyzer
from app.modules.resume.analyzer.parser import PDFParseError, validate_and_extract_text
from app.modules.resume.builder import service as builder
from app.modules.resume.builder.state import SECTIONS
from app.modules.resume.exporter.exporter import create_resume_pdf
from app.modules.resume.models import ResumeAnalysis
from app.modules.resume.schemas import (
    Approval,
    ApprovalResult,
    BuilderStart,
    BuilderStatus,
    Comparison,
    EditContent,
    ResumeBuilderAnswerRequest,
    ResumeBuilderAnswerResponse,
    ResumeBuilderSessionResponse,
    StoredAnalysis,
)

router = APIRouter(tags=["Resume"])


def pdf(text):
    return Response(
        create_resume_pdf(text),
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="resume.pdf"'},
    )


@router.post("/resumes/analyze", response_model=StoredAnalysis)
def analyze(
    db: Database,
    student: StudentId,
    resume: Annotated[UploadFile, File()],
    job_title: Annotated[str | None, Form(max_length=255)] = None,
    job_description: Annotated[str | None, Form(max_length=12000)] = None,
):
    if resume.content_type not in ("application/pdf", "application/octet-stream"):
        raise HTTPException(422, "Upload a PDF resume.")
    try:
        text = validate_and_extract_text(
            resume.file.read(settings.max_upload_size_bytes + 1), settings.max_upload_size_bytes
        )
    except PDFParseError as exc:
        raise HTTPException(422, str(exc)) from exc
    return analyzer.analyze_resume(db, student, text, job_title, job_description)


@router.get("/resumes/analyses", response_model=list[StoredAnalysis])
def history(db: Database, student: StudentId):
    rows = (
        db.query(ResumeAnalysis).filter_by(student_id=student).order_by(ResumeAnalysis.created_at.desc())
    )
    return [analyzer.view(row) for row in rows]


@router.get("/resumes/analyses/compare", response_model=Comparison)
def compare(a: str, b: str, db: Database, student: StudentId):
    first, second = [analyzer.load(db, student, key) for key in (a, b)]
    return {
        "a": analyzer.view(first),
        "b": analyzer.view(second),
        "score_delta": second.resume_score - first.resume_score,
        "section_deltas": {
            key: value - first.section_scores[key]
            for key, value in second.section_scores.items()
            if value is not None and first.section_scores.get(key) is not None
        },
    }


@router.get("/resumes/analyses/{analysis_id}", response_model=StoredAnalysis)
def analysis(analysis_id: str, db: Database, student: StudentId):
    return analyzer.view(analyzer.load(db, student, analysis_id))


@router.put("/resumes/analyses/{analysis_id}/improved-content", response_model=StoredAnalysis)
def edit(analysis_id: str, data: EditContent, db: Database, student: StudentId):
    row = analyzer.load(db, student, analysis_id)
    row.improved_content = data.model_dump()
    record(db, student, "resume_edited", row)
    return analyzer.view(row)


@router.post("/resumes/analyses/{analysis_id}/export")
def export_analysis(analysis_id: str, db: Database, student: StudentId):
    return pdf(analyzer.load(db, student, analysis_id).improved_content["text"])


@router.post("/resumes/builder/start", response_model=ResumeBuilderSessionResponse)
def start_form(data: Annotated[BuilderStart, Form()], db: Database, student: StudentId):
    return builder.start(db, student, data)


@router.post("/resume-builder/sessions", response_model=ResumeBuilderSessionResponse)
def start(data: BuilderStart, db: Database, student: StudentId):
    return builder.start(db, student, data)


@router.get("/resumes/builder/session", response_model=ResumeBuilderSessionResponse)
def active(db: Database, student: StudentId):
    return builder.view(builder.load(db, student))


@router.get("/resumes/builder/sessions/{session_id}", response_model=ResumeBuilderSessionResponse)
@router.get("/resume-builder/sessions/{session_id}", response_model=ResumeBuilderSessionResponse)
def session(session_id: str, db: Database, student: StudentId):
    return builder.view(builder.load(db, student, session_id))


@router.post("/resumes/builder/sessions/{session_id}/answer", response_model=ResumeBuilderAnswerResponse)
@router.post("/resume-builder/sessions/{session_id}/answers", response_model=ResumeBuilderAnswerResponse)
def answer(session_id: str, data: ResumeBuilderAnswerRequest, db: Database, student: StudentId):
    return builder.answer(db, student, session_id, data)


@router.post("/resumes/builder/sessions/{session_id}/approve", response_model=ApprovalResult)
def approve_form(
    session_id: str,
    section: Annotated[str, Form()],
    content: Annotated[str, Form(min_length=1, max_length=6000)],
    db: Database,
    student: StudentId,
):
    if not content.strip():
        raise HTTPException(422, "Enter section content.")
    return builder.approve(db, student, session_id, section, content.strip())


@router.post(
    "/resume-builder/sessions/{session_id}/sections/{section}/approve", response_model=ApprovalResult
)
def approve(session_id: str, section: str, data: Approval, db: Database, student: StudentId):
    return builder.approve(db, student, session_id, section, data.content)


@router.get("/resumes/builder/sessions/{session_id}/status", response_model=BuilderStatus)
def status(session_id: str, db: Database, student: StudentId):
    row = builder.load(db, student, session_id)
    return dict(
        id=row.id,
        status=row.status,
        current_section=row.current_section,
        total_sections=len(SECTIONS),
        completed_sections=[s["section"] for s in row.approved_sections],
        **row.progress,
    )


@router.get("/resumes/builder/sessions/{session_id}/export")
@router.post("/resume-builder/sessions/{session_id}/export")
def export(session_id: str, db: Database, student: StudentId):
    return pdf(builder.export(builder.load(db, student, session_id)))


@router.get("/resumes/builder/sessions/{session_id}/export-text")
def export_text(session_id: str, db: Database, student: StudentId):
    return {"resume_text": builder.export(builder.load(db, student, session_id))}


@router.post("/resume-builder/sessions/{session_id}/analyze", response_model=StoredAnalysis)
def reanalyze(session_id: str, db: Database, student: StudentId):
    row = builder.load(db, student, session_id)
    return analyzer.analyze_resume(db, student, builder.export(row), row.job_title, row.job_description)
