import pytest

from app.assessment.repository import CooldownRegistry, SessionRepository
from app.assessment.service import AssessmentService


def _finished_exam(question_repository):
    service = AssessmentService(
        bank=question_repository, store=SessionRepository(), cooldown_registry=CooldownRegistry()
    )
    started = service.generate_exam(
        student_id="stu-1",
        grade="5",
        subject="Math",
        topics=["T1"],
        kg_edges=[],
        tie_breaker_order={"T1": 0},
    )
    exam_id, qid = started["exam_id"], started["question"]["question_id"]
    # fastest path to a finished exam: fail L1 twice -> BELOW_L1
    service.process_answer(exam_id=exam_id, question_id=qid, student_answer="B")
    session = service.store.get(exam_id)
    service.process_answer(exam_id=exam_id, question_id=session.current_question_id, student_answer="B")
    assert service.store.get(exam_id).is_finished
    return service, exam_id


def test_get_report_calls_llm_exactly_once_when_requested_twice(question_repository, monkeypatch):
    calls = []

    def fake_generate_text(system_prompt, user_content, max_tokens=2000):
        calls.append(user_content)
        return "REPORT TEXT"

    monkeypatch.setattr("app.assessment.service.llm_client.generate_text", fake_generate_text)

    service, exam_id = _finished_exam(question_repository)

    first = service.get_report(exam_id)
    second = service.get_report(exam_id)

    assert first == "REPORT TEXT"
    assert second == "REPORT TEXT"
    assert len(calls) == 1, "second get_report() call should hit the cache, not the LLM again"


def test_get_report_raises_for_unfinished_exam(question_repository):
    service = AssessmentService(
        bank=question_repository, store=SessionRepository(), cooldown_registry=CooldownRegistry()
    )
    started = service.generate_exam(
        student_id="stu-1",
        grade="5",
        subject="Math",
        topics=["T1"],
        kg_edges=[],
        tie_breaker_order={"T1": 0},
    )
    with pytest.raises(ValueError, match="not finished"):
        service.get_report(started["exam_id"])


def test_get_report_raises_for_unknown_exam_id(question_repository):
    service = AssessmentService(
        bank=question_repository, store=SessionRepository(), cooldown_registry=CooldownRegistry()
    )
    with pytest.raises(ValueError, match="Unknown exam_id"):
        service.get_report("does-not-exist")
