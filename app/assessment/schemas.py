"""
Pydantic schemas: the HTTP-facing contract for the assessment feature.

These are intentionally separate from models.py (the internal domain
dataclasses). schemas.py is what the client sends/receives; models.py is
what the service/repository work with internally. Keeping them separate
means the internal domain shape can evolve without breaking the public API.
"""

from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Endpoint 0: catalog (subjects -> topics currently in the bank)
# ---------------------------------------------------------------------------
class CatalogResponse(BaseModel):
    subjects: Dict[str, List[str]] = Field(
        description="subject name -> ordered list of topic_name values available for it in the bank"
    )


# ---------------------------------------------------------------------------
# Endpoint 1: generate exam
# ---------------------------------------------------------------------------
class GenerateExamRequest(BaseModel):
    student_id: str
    grade: str
    subject: str
    topics: List[str]
    kg_edges: List[Tuple[str, str]] = Field(
        default_factory=list,
        description="(prerequisite_topic, dependent_topic) pairs from the knowledge graph",
    )
    tie_breaker_order: Dict[str, int] = Field(
        default_factory=dict,
        description="topic_name -> numeric order, used to break ties between parallel topics",
    )


class QuestionOut(BaseModel):
    question_id: str
    topic_name: str
    difficulty_level: str
    question_type: str
    question: Dict[str, Any]


class GenerateExamResponse(BaseModel):
    exam_id: str
    question: QuestionOut
    question_timeout_seconds: int


# ---------------------------------------------------------------------------
# Endpoint 2: submit / process an answer
# ---------------------------------------------------------------------------
class SubmitAnswerRequest(BaseModel):
    exam_id: str
    question_id: str
    # MCQ: "B". MSQ: ["A", "C"]. None is a timeout/unanswered question.
    student_answer: Optional[str | List[str]] = None


class AnsweredQuestionOut(BaseModel):
    question_id: str
    difficulty: str
    question_text: str
    options: Dict[str, str]
    question_type: str
    student_answer: Optional[str | List[str]]
    correct_answer: str | List[str]
    is_correct: bool


class TopicSummaryOut(BaseModel):
    topic_name: str
    confirmed_level: str
    answers: List[AnsweredQuestionOut]


class SubmitAnswerResponse(BaseModel):
    status: str
    exam_id: Optional[str] = None
    topic: Optional[str] = None
    question: Optional[QuestionOut] = None
    question_timeout_seconds: Optional[int] = None
    reason: Optional[str] = None
    # populated only when status == "exam_ended": the full exam, topic by
    # topic, with every question answered, correct/incorrect, and the
    # correct answer for anything answered wrong.
    results: Optional[List[TopicSummaryOut]] = None


# ---------------------------------------------------------------------------
# Endpoint 3: assessment report
# ---------------------------------------------------------------------------
class ReportResponse(BaseModel):
    exam_id: str
    report: str
