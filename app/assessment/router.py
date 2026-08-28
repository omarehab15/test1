"""
HTTP layer for the assessment feature: three endpoints, thin — all they do
is validate the request (via schemas.py), call the service, and translate
domain errors into HTTP errors.
"""

from fastapi import APIRouter, Depends, HTTPException

from app.core.llm_client import LLMConfigError
from .schemas import (
    CatalogResponse,
    GenerateExamRequest,
    GenerateExamResponse,
    ReportResponse,
    SubmitAnswerRequest,
    SubmitAnswerResponse,
)
from .service import AssessmentService, get_assessment_service

router = APIRouter(prefix="/assessment", tags=["assessment"])


@router.get("/catalog", response_model=CatalogResponse)
def get_catalog(
    service: AssessmentService = Depends(get_assessment_service),
) -> CatalogResponse:
    """
    What subjects/topics actually exist in the currently-loaded question
    bank. Clients (the Streamlit UI, or any other frontend) should call
    this instead of hard-coding subject/topic lists, so the UI always
    matches whatever bank is loaded — today's local JSON file, or
    tomorrow's remote endpoint, with zero UI code changes either way.
    """
    return CatalogResponse(subjects=service.get_catalog())


@router.post("/generate-exam", response_model=GenerateExamResponse)
def generate_exam(
    payload: GenerateExamRequest,
    service: AssessmentService = Depends(get_assessment_service),
) -> GenerateExamResponse:
    """Build the adaptive exam blueprint and return the first question."""
    try:
        result = service.generate_exam(
            student_id=payload.student_id,
            grade=payload.grade,
            subject=payload.subject,
            topics=payload.topics,
            kg_edges=payload.kg_edges,
            tie_breaker_order=payload.tie_breaker_order,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return result


@router.post("/exam-process", response_model=SubmitAnswerResponse)
def submit_answer(
    payload: SubmitAnswerRequest,
    service: AssessmentService = Depends(get_assessment_service),
) -> SubmitAnswerResponse:
    """Grade the submitted answer and advance the adaptive state machine."""
    try:
        result = service.process_answer(
            exam_id=payload.exam_id,
            question_id=payload.question_id,
            student_answer=payload.student_answer,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return result


@router.get("/{exam_id}/report", response_model=ReportResponse)
def get_report(
    exam_id: str,
    service: AssessmentService = Depends(get_assessment_service),
) -> ReportResponse:
    """Generate the final assessment report for a finished exam."""
    try:
        report_text = service.get_report(exam_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except LLMConfigError as exc:
        # e.g. the selected provider's API key is missing, or the provider call failed
        raise HTTPException(status_code=503, detail=str(exc))
    return ReportResponse(exam_id=exam_id, report=report_text)
