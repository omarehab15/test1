"""
Application entrypoint.

Run locally with:
    python -m app.main
    # or
    uvicorn app.main:app --reload
"""

import logging

import uvicorn
from fastapi import FastAPI

from app.assessment.models import Difficulty, QuestionType
from app.assessment.repository import get_question_repository
from app.assessment.router import router as assessment_router
from app.core.config import settings
from app.core.logging_config import setup_logging

setup_logging()
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Assessment Engine API",
    description="Adaptive assessment engine (topic-by-topic L1/L2/L3 level confirmation)",
    version="0.1.0",
)

app.include_router(assessment_router)


@app.on_event("startup")
def _validate_bank_on_startup() -> None:
    """
    Load the question bank (triggers QuestionRepository._load(), which
    already logs how many questions/subjects it found) and run a coarse
    coverage sanity check over EVERYTHING currently in it.

    This is a non-blocking warning, not a hard failure: the bank is
    expected to grow subject-by-subject/grade-by-grade over time, so a gap
    somewhere is normal during development. Each individual exam's own
    snapshot is still strictly validated (and will 400) at generate_exam
    time regardless of what this check finds — see AssessmentService.generate_exam.
    """
    bank = get_question_repository()
    missing = bank.validate_any_type_coverage(
        difficulties=[Difficulty.L1, Difficulty.L2, Difficulty.L3],
        question_types=[QuestionType.MCQ, QuestionType.MSQ],
    )
    if missing:
        preview = ", ".join(f"{subject}/{topic}/{difficulty.value}" for subject, topic, difficulty in missing[:20])
        more = f" (+{len(missing) - 20} more)" if len(missing) > 20 else ""
        logger.warning(
            "Question bank has %d mixed-question coverage gap(s) across L1/L2/L3 (neither MCQ nor MSQ available): %s%s",
            len(missing),
            preview,
            more,
        )
    else:
        logger.info(
            "Question bank coverage check passed: every subject/topic has an MCQ or MSQ for L1/L2/L3."
        )


@app.get("/health", tags=["health"])
def health_check() -> dict:
    return {"status": "ok"}


if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=settings.api_reload,
    )
