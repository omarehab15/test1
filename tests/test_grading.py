import pytest

from app.assessment.models import Difficulty, Question, QuestionType
from app.assessment.service import _grade_answer, _grade_mcq, _grade_msq


def _mcq_question(answer: str = "B") -> Question:
    return Question(
        question_id="Q-1",
        node_id="NODE-1",
        topic_name="T1",
        question={"text": "2 + 2?", "options": {"A": "3", "B": "4", "C": "5"}},
        answer=answer,
        difficulty_level=Difficulty.L1,
        question_type=QuestionType.MCQ,
    )


def _msq_question(answer: list[str] | None = None) -> Question:
    return Question(
        question_id="Q-2",
        node_id="NODE-1",
        topic_name="T1",
        question={"text": "Select primes", "options": {"A": "2", "B": "4", "C": "5"}},
        answer=answer or ["A", "C"],
        difficulty_level=Difficulty.L1,
        question_type=QuestionType.MSQ,
    )


@pytest.mark.parametrize(
    "given,expected",
    [
        ("B", True),
        ("b", True),
        (" B ", True),
        ("A", False),
        ("", False),
    ],
)
def test_grade_mcq_is_case_and_whitespace_forgiving(given, expected):
    question = _mcq_question(answer="B")
    assert _grade_mcq(question, given) is expected


def test_grade_answer_treats_none_as_incorrect():
    question = _mcq_question(answer="B")
    assert _grade_answer(question, None) is False


def test_grade_answer_dispatches_to_mcq_grader():
    question = _mcq_question(answer="B")
    assert _grade_answer(question, "B") is True
    assert _grade_answer(question, "C") is False


@pytest.mark.parametrize(
    "given,expected",
    [
        (["A", "C"], True),
        (["c", " a "], True),
        (["A"], False),
        (["A", "B", "C"], False),
        (["A", "A", "C"], False),
        (["A", "Z"], False),
        ("A", False),
    ],
)
def test_grade_msq_requires_exact_valid_unique_selection(given, expected):
    question = _msq_question()
    assert _grade_msq(question, given) is expected
    assert _grade_answer(question, given) is expected
