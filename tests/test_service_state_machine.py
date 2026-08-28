"""
Exercises every path through the adaptive state machine described in
service.py's module docstring, driving it through AssessmentService exactly
like the HTTP layer does (generate_exam -> repeated process_answer calls).

Every fixture question's correct answer is "A" (see conftest.py), so
"A" = correct, "B" = incorrect, deterministically.
"""

from app.assessment.models import ConfirmedLevel
from app.assessment.repository import CooldownRegistry, SessionRepository
from app.assessment.service import AssessmentService


def _service(question_repository) -> AssessmentService:
    return AssessmentService(
        bank=question_repository,
        store=SessionRepository(),
        cooldown_registry=CooldownRegistry(),
    )


def _generate(service, topics=("T1", "T2")):
    return service.generate_exam(
        student_id="stu-1",
        grade="5",
        subject="Math",
        topics=list(topics),
        kg_edges=[],
        tie_breaker_order={t: i for i, t in enumerate(topics)},
    )


def _answer(service, exam_id, question_id, correct: bool):
    return service.process_answer(
        exam_id=exam_id, question_id=question_id, student_answer=("A" if correct else "B")
    )


def test_l3_confirmed_on_first_attempt_then_moves_to_next_topic(question_repository):
    service = _service(question_repository)
    started = _generate(service)
    exam_id, qid = started["exam_id"], started["question"]["question_id"]

    # L1 correct -> L3 asked
    outcome = _answer(service, exam_id, qid, correct=True)
    assert outcome["status"] == "next_question"
    assert outcome["question"]["difficulty_level"] == "L3"

    # L3 correct -> topic done (L3 confirmed), next topic's L1 question issued
    outcome = _answer(service, exam_id, outcome["question"]["question_id"], correct=True)
    assert outcome["status"] == "next_topic_first_question"
    assert outcome["topic"] == "T2"
    assert outcome["question"]["difficulty_level"] == "L1"

    session = service.store.get(exam_id)
    assert session.results["T1"].confirmed_level == ConfirmedLevel.L3


def test_below_l1_when_both_l1_attempts_fail(question_repository):
    service = _service(question_repository)
    started = _generate(service)
    exam_id, qid = started["exam_id"], started["question"]["question_id"]

    # L1 wrong -> retry with a different L1 question
    outcome = _answer(service, exam_id, qid, correct=False)
    assert outcome["status"] == "next_question"
    assert outcome["question"]["difficulty_level"] == "L1"
    assert outcome["question"]["question_id"] != qid

    # L1 retry wrong -> exam ends, BELOW_L1
    outcome = _answer(service, exam_id, outcome["question"]["question_id"], correct=False)
    assert outcome["status"] == "exam_ended"

    session = service.store.get(exam_id)
    assert session.results["T1"].confirmed_level == ConfirmedLevel.BELOW_L1
    # T2 was never reached
    assert session.results["T2"].confirmed_level == ConfirmedLevel.NOT_ASSESSED
    assert session.is_finished is True


def test_l1_confirmed_when_l3_and_l2_both_fail(question_repository):
    service = _service(question_repository)
    started = _generate(service)
    exam_id, qid = started["exam_id"], started["question"]["question_id"]

    outcome = _answer(service, exam_id, qid, correct=True)  # L1 correct -> L3 asked
    outcome = _answer(service, exam_id, outcome["question"]["question_id"], correct=False)  # L3 wrong -> L2 asked
    assert outcome["question"]["difficulty_level"] == "L2"

    outcome = _answer(service, exam_id, outcome["question"]["question_id"], correct=False)  # L2 wrong -> ends, L1
    assert outcome["status"] == "exam_ended"

    session = service.store.get(exam_id)
    assert session.results["T1"].confirmed_level == ConfirmedLevel.L1


def test_l2_confirmed_when_l2_passes_but_l3_retry_fails(question_repository):
    service = _service(question_repository)
    started = _generate(service)
    exam_id, qid = started["exam_id"], started["question"]["question_id"]

    outcome = _answer(service, exam_id, qid, correct=True)  # L1 correct -> L3
    outcome = _answer(service, exam_id, outcome["question"]["question_id"], correct=False)  # L3 wrong -> L2
    outcome = _answer(service, exam_id, outcome["question"]["question_id"], correct=True)  # L2 correct -> L3 retry
    assert outcome["question"]["difficulty_level"] == "L3"

    outcome = _answer(service, exam_id, outcome["question"]["question_id"], correct=False)  # L3 retry wrong -> L2
    assert outcome["status"] == "exam_ended"

    session = service.store.get(exam_id)
    assert session.results["T1"].confirmed_level == ConfirmedLevel.L2


def test_l3_confirmed_via_retry_path_uses_a_different_l3_question(question_repository):
    service = _service(question_repository)
    started = _generate(service)
    exam_id, qid = started["exam_id"], started["question"]["question_id"]

    outcome = _answer(service, exam_id, qid, correct=True)  # L1 correct -> L3
    first_l3_id = outcome["question"]["question_id"]
    outcome = _answer(service, exam_id, first_l3_id, correct=False)  # L3 wrong -> L2
    outcome = _answer(service, exam_id, outcome["question"]["question_id"], correct=True)  # L2 correct -> L3 retry
    retry_l3_id = outcome["question"]["question_id"]

    # the retry must not repeat the same L3 question already asked
    assert retry_l3_id != first_l3_id

    outcome = _answer(service, exam_id, retry_l3_id, correct=True)  # L3 retry correct -> topic done, L3
    assert outcome["status"] == "next_topic_first_question"

    session = service.store.get(exam_id)
    assert session.results["T1"].confirmed_level == ConfirmedLevel.L3


def test_generate_exam_raises_when_bank_missing_coverage(question_repository):
    import pytest

    service = _service(question_repository)
    with pytest.raises(ValueError, match="missing coverage"):
        _generate(service, topics=["NoSuchTopic"])


def test_already_finished_exam_returns_cached_results_without_reprocessing(question_repository):
    service = _service(question_repository)
    started = _generate(service)
    exam_id, qid = started["exam_id"], started["question"]["question_id"]

    _answer(service, exam_id, qid, correct=False)
    outcome = _answer(service, exam_id, service.store.get(exam_id).current_question_id, correct=False)
    assert outcome["status"] == "exam_ended"

    # asking again after the exam is finished must not raise or re-grade
    again = _answer(service, exam_id, "irrelevant-question-id", correct=True)
    assert again["status"] == "exam_ended"
    assert again["reason"] == "already_finished"
