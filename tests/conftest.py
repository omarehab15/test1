"""
Shared pytest fixtures.

The fixture bank below is intentionally tiny and deterministic:
  - two topics, "T1" and "T2"
  - two MCQ questions per (topic, difficulty) combination
  - every question's correct answer is "A"

That means tests can drive the adaptive state machine deterministically by
just sending student_answer="A" (correct) or "B" (incorrect), and there are
always two questions per (topic, difficulty) so retry logic (which must
avoid repeating the same question) has something to pick between.
"""

import json
from datetime import timedelta
from pathlib import Path

import pytest

from app.assessment.models import Difficulty, Question, QuestionType
from app.assessment.repository import CooldownRegistry, ExamQuestionBank, QuestionRepository


def _make_question_dict(topic: str, difficulty: str, index: int, subject: str = "Math") -> dict:
    qid = f"Q-{topic}-{difficulty}-{index}"
    return {
        "question_id": qid,
        "node_id": f"NODE-{topic}",
        "topic_name": topic,
        "question": {
            "text": f"[{topic}/{difficulty}] sample question #{index}",
            "options": {"A": "correct option", "B": "wrong option"},
        },
        "answer": "A",
        "difficulty_level": difficulty,
        "question_type": "MCQ",
        "Justification": "fixture question",
        "metadata": {"subject": subject},
        "validation": {},
    }


def _build_fixture_bank_data(topics=("T1", "T2"), subject: str = "Math") -> list:
    data = []
    for topic in topics:
        for difficulty in ("L1", "L2", "L3"):
            for i in (1, 2):
                data.append(_make_question_dict(topic, difficulty, i, subject=subject))
    return data


@pytest.fixture
def fixture_bank_data() -> list:
    return _build_fixture_bank_data()


@pytest.fixture
def fixture_questions(fixture_bank_data) -> list:
    return [Question.from_dict(d) for d in fixture_bank_data]


@pytest.fixture
def fixture_bank_path(tmp_path: Path, fixture_bank_data) -> str:
    path = tmp_path / "questions.json"
    path.write_text(json.dumps(fixture_bank_data, ensure_ascii=False), encoding="utf-8")
    return str(path)


@pytest.fixture
def question_repository(fixture_bank_path) -> QuestionRepository:
    return QuestionRepository(fixture_bank_path)


@pytest.fixture
def cooldown_registry() -> CooldownRegistry:
    # Short cooldown so tests that need to exercise the "all under cooldown"
    # reset path can do so quickly if needed, without waiting real time.
    return CooldownRegistry(cooldown_duration=timedelta(days=14))


@pytest.fixture
def exam_bank(fixture_questions, cooldown_registry) -> ExamQuestionBank:
    return ExamQuestionBank(questions=fixture_questions, cooldown=cooldown_registry)
