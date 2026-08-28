from datetime import datetime, timedelta

import pytest

from app.assessment.models import Difficulty, Question, QuestionType
from app.assessment.repository import CooldownRegistry, ExamQuestionBank, find_missing_coverage


# ---------------------------------------------------------------------------
# find_missing_coverage
# ---------------------------------------------------------------------------
def test_find_missing_coverage_empty_when_fully_covered(fixture_questions):
    missing = find_missing_coverage(
        fixture_questions,
        topics=["T1", "T2"],
        difficulties=[Difficulty.L1, Difficulty.L2, Difficulty.L3],
        question_types=[QuestionType.MCQ],
    )
    assert missing == []


def test_find_missing_coverage_reports_gaps(fixture_questions):
    # T3 doesn't exist at all in the fixture bank -> every combo is missing
    missing = find_missing_coverage(
        fixture_questions,
        topics=["T1", "T3"],
        difficulties=[Difficulty.L1, Difficulty.L2],
        question_types=[QuestionType.MCQ],
    )
    assert (("T3", Difficulty.L1, QuestionType.MCQ)) in missing
    assert (("T3", Difficulty.L2, QuestionType.MCQ)) in missing
    assert not any(topic == "T1" for topic, _, _ in missing)


def test_validate_any_type_coverage_accepts_a_single_available_type(question_repository):
    assert question_repository.validate_any_type_coverage(
        difficulties=[Difficulty.L1, Difficulty.L2, Difficulty.L3],
        question_types=[QuestionType.MCQ, QuestionType.MSQ],
    ) == []


# ---------------------------------------------------------------------------
# QuestionRepository.get_questions_for_exam — subject/topic scoping
# ---------------------------------------------------------------------------
def test_get_questions_for_exam_filters_by_subject_and_topics(question_repository):
    got = question_repository.get_questions_for_exam(subject="Math", grade="5", topics=["T1"])
    assert got
    assert all(q.topic_name == "T1" for q in got)
    assert all(q.metadata.get("subject") == "Math" for q in got)


def test_get_questions_for_exam_excludes_other_subjects(question_repository):
    got = question_repository.get_questions_for_exam(subject="Science", grade="5", topics=["T1"])
    assert got == []


def test_get_questions_for_exam_excludes_unrequested_topics(question_repository):
    got = question_repository.get_questions_for_exam(subject="Math", grade="5", topics=["T1"])
    assert not any(q.topic_name == "T2" for q in got)


# ---------------------------------------------------------------------------
# CooldownRegistry
# ---------------------------------------------------------------------------
def test_cooldown_registry_marks_and_checks():
    registry = CooldownRegistry(cooldown_duration=timedelta(days=14))
    assert registry.is_under_cooldown("Q-1") is False
    registry.mark_used("Q-1")
    assert registry.is_under_cooldown("Q-1") is True


def test_cooldown_registry_expires_after_duration():
    registry = CooldownRegistry(cooldown_duration=timedelta(hours=1))
    now = datetime.utcnow()
    registry.mark_used("Q-1", when=now - timedelta(hours=2))
    assert registry.is_under_cooldown("Q-1", now=now) is False


def test_cooldown_registry_reset_clears_entries():
    registry = CooldownRegistry(cooldown_duration=timedelta(days=14))
    registry.mark_used("Q-1")
    registry.mark_used("Q-2")
    registry.reset(["Q-1"])
    assert registry.is_under_cooldown("Q-1") is False
    assert registry.is_under_cooldown("Q-2") is True


def test_cooldown_registry_is_shared_across_independent_exam_banks(fixture_questions, cooldown_registry):
    """
    The whole point of pulling cooldown out into its own registry: two
    different ExamQuestionBank snapshots (i.e. two different exams/students)
    that share the same CooldownRegistry instance must see each other's
    cooldown state, even though they don't share a question bank.
    """
    bank_a = ExamQuestionBank(questions=fixture_questions, cooldown=cooldown_registry)
    bank_b = ExamQuestionBank(questions=fixture_questions, cooldown=cooldown_registry)

    chosen = bank_a.select_question("T1", Difficulty.L1, QuestionType.MCQ)
    assert cooldown_registry.is_under_cooldown(chosen.question_id) is True

    # bank_b sees the same cooldown state via the shared registry
    assert bank_b.cooldown is bank_a.cooldown


# ---------------------------------------------------------------------------
# ExamQuestionBank.select_question
# ---------------------------------------------------------------------------
def test_select_question_raises_when_no_match(exam_bank):
    with pytest.raises(ValueError):
        exam_bank.select_question("NoSuchTopic", Difficulty.L1, QuestionType.MCQ)


def test_select_question_excludes_already_asked_ids(exam_bank):
    first = exam_bank.select_question("T1", Difficulty.L1, QuestionType.MCQ)
    second = exam_bank.select_question("T1", Difficulty.L1, QuestionType.MCQ, exclude_ids=[first.question_id])
    assert second.question_id != first.question_id


def test_select_question_falls_back_when_every_match_already_asked(exam_bank):
    # Fixture bank has exactly 2 L1 questions for T1; excluding both should
    # still return a valid question rather than raising.
    q1 = exam_bank.select_question("T1", Difficulty.L1, QuestionType.MCQ)
    q2 = exam_bank.select_question("T1", Difficulty.L1, QuestionType.MCQ, exclude_ids=[q1.question_id])
    q3 = exam_bank.select_question(
        "T1", Difficulty.L1, QuestionType.MCQ, exclude_ids=[q1.question_id, q2.question_id]
    )
    assert q3.question_id in {q1.question_id, q2.question_id}


def test_select_question_resets_cooldown_when_all_matches_cooling_down(fixture_questions):
    registry = CooldownRegistry(cooldown_duration=timedelta(days=14))
    bank = ExamQuestionBank(questions=fixture_questions, cooldown=registry)

    t1_l1_ids = [q.question_id for q in fixture_questions if q.topic_name == "T1" and q.difficulty_level == Difficulty.L1]
    for qid in t1_l1_ids:
        registry.mark_used(qid)
    assert all(registry.is_under_cooldown(qid) for qid in t1_l1_ids)

    # every matching question is under cooldown -> select_question must
    # reset cooldown for the whole matching set and still return a question
    chosen = bank.select_question("T1", Difficulty.L1, QuestionType.MCQ)
    assert chosen.question_id in t1_l1_ids


# ---------------------------------------------------------------------------
# ExamQuestionBank.get_node_id — ASCII-safe identifier for logging, even
# when topic_name is in Arabic (or any other non-ASCII script).
# ---------------------------------------------------------------------------
def test_get_node_id_returns_the_question_node_id(exam_bank):
    assert exam_bank.get_node_id("T1") == "NODE-T1"


def test_get_node_id_falls_back_to_topic_name_when_topic_unknown(exam_bank):
    assert exam_bank.get_node_id("NoSuchTopic") == "NoSuchTopic"


def test_get_node_id_is_ascii_even_for_non_ascii_topic_names(fixture_questions, cooldown_registry):
    # simulate a bank with an Arabic topic name, like the real question bank has
    arabic_topic = "خلية النبات والحيوان"
    q = Question(
        question_id="Q-CELL-L1-1",
        node_id="NODE-CELL",
        topic_name=arabic_topic,
        question={"text": "?", "options": {"A": "x", "B": "y"}},
        answer="A",
        difficulty_level=Difficulty.L1,
        question_type=QuestionType.MCQ,
        metadata={"subject": "Science"},
    )
    bank = ExamQuestionBank(questions=[q], cooldown=cooldown_registry)
    node_id = bank.get_node_id(arabic_topic)
    assert node_id == "NODE-CELL"
    assert node_id.isascii()
