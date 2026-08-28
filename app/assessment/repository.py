"""
Data-access layer for the assessment feature.

Three things live here, all MVP implementations that can be swapped for a
real database / remote service later without touching service.py (which
only talks to the thin interfaces below):

- QuestionRepository: the "source" bank. Today it's a JSON file loaded once
  at process startup. Tomorrow `get_questions_for_exam()` can call a remote
  endpoint instead — every other method (get_catalog, validate coverage)
  and every caller stays the same.
- ExamQuestionBank: a small, per-exam SNAPSHOT of just the questions needed
  for one exam (subject + topics), built once in generate_exam() and kept
  on the ExamSession for the lifetime of that exam (through to report
  generation). This is what actually gets asked/graded/reported on — see
  the "why a snapshot" note below.
- SessionRepository: exam-session storage, currently a plain in-memory dict.

Cooldown bookkeeping is deliberately NOT owned by either bank class: it's
global (shared across every student, every exam, every subject) and must
outlive any single exam's question snapshot, so it lives in its own
CooldownRegistry singleton below.

Why a per-exam snapshot instead of one shared bank?
----------------------------------------------------
Once the question source becomes a remote endpoint keyed by
(subject, grade), the data that endpoint hands back for one exam is not
guaranteed to be the same over time or across grades sharing a topic name
(e.g. "Fractions" for grade 5 vs grade 9 could be totally different
question sets). Freezing the exact set an exam was generated against, and
reusing that same set for grading + the final report, means:
  - a student's answers are always graded against the question they were
    actually shown, even if the source bank changes mid-exam elsewhere
  - no need to encode `grade` into the matching logic at all — the
    snapshot IS already scoped correctly the moment it's fetched
"""

import logging
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.core.config import settings
from .models import Difficulty, ExamSession, Question, QuestionType

logger = logging.getLogger(__name__)

DEFAULT_COOLDOWN_DURATION = settings.cooldown_duration  # "every two weeks" by default, configurable via .env
DEFAULT_BANK_PATH = Path(__file__).resolve().parent / "data" / "questions.json"


# ---------------------------------------------------------------------------
# Coverage validation — shared by the full source bank (startup sanity
# check) and by a single exam's snapshot (generate_exam-time check).
# ---------------------------------------------------------------------------
def _match_questions(
    questions: List[Question], topic: str, difficulty: Difficulty, qtype: QuestionType
) -> List[Question]:
    return [
        q
        for q in questions
        if q.topic_name == topic and q.difficulty_level == difficulty and q.question_type == qtype
    ]


def find_missing_coverage(
    questions: List[Question],
    topics: List[str],
    difficulties: List[Difficulty],
    question_types: List[QuestionType],
) -> List[Tuple[str, Difficulty, QuestionType]]:
    """
    Returns every (topic, difficulty, type) combination in the given
    cross-product that has ZERO matching questions in `questions`.
    Empty list = fully covered.
    """
    missing = []
    for topic in topics:
        for diff in difficulties:
            for qtype in question_types:
                if not _match_questions(questions, topic, diff, qtype):
                    missing.append((topic, diff, qtype))
    return missing


# ---------------------------------------------------------------------------
# Cooldown — GLOBAL, shared across all students/exams/subjects, and
# independent of any particular ExamQuestionBank snapshot's lifetime.
# ---------------------------------------------------------------------------
@dataclass
class CooldownRegistry:
    # question_id -> last_used_at
    last_used: Dict[str, datetime] = field(default_factory=dict)
    cooldown_duration: timedelta = DEFAULT_COOLDOWN_DURATION

    def mark_used(self, question_id: str, when: Optional[datetime] = None) -> None:
        self.last_used[question_id] = when or datetime.utcnow()

    def is_under_cooldown(self, question_id: str, now: Optional[datetime] = None) -> bool:
        now = now or datetime.utcnow()
        last = self.last_used.get(question_id)
        if last is None:
            return False
        return (now - last) < self.cooldown_duration

    def reset(self, question_ids: List[str]) -> None:
        for qid in question_ids:
            self.last_used.pop(qid, None)


# ---------------------------------------------------------------------------
# Per-exam question snapshot
# ---------------------------------------------------------------------------
class ExamQuestionBank:
    """
    The exact, frozen set of questions available to ONE exam session, plus
    the selection rules (cooldown-aware, retry-aware) for picking the next
    question from it. Built once by QuestionRepository.get_questions_for_exam()
    at generate_exam time and then reused for every subsequent question
    pick, grading lookup, and report lookup for that same exam.
    """

    def __init__(self, questions: List[Question], cooldown: CooldownRegistry):
        self.questions = questions
        self.cooldown = cooldown

    def validate_coverage(
        self, topics: List[str], difficulties: List[Difficulty], question_types: List[QuestionType]
    ) -> List[Tuple[str, Difficulty, QuestionType]]:
        return find_missing_coverage(self.questions, topics, difficulties, question_types)

    def _match(self, topic: str, difficulty: Difficulty, qtype: Optional[QuestionType]) -> List[Question]:
        if qtype is None:
            return [q for q in self.questions if q.topic_name == topic and q.difficulty_level == difficulty]
        return _match_questions(self.questions, topic, difficulty, qtype)

    def validate_any_type_coverage(
        self, topics: List[str], difficulties: List[Difficulty], question_types: List[QuestionType]
    ) -> List[Tuple[str, Difficulty]]:
        """Return topic/difficulty pairs with no question of any allowed type."""
        missing = []
        for topic in topics:
            for difficulty in difficulties:
                if not any(self._match(topic, difficulty, qtype) for qtype in question_types):
                    missing.append((topic, difficulty))
        return missing

    def select_question(
        self,
        topic: str,
        difficulty: Difficulty,
        qtype: Optional[QuestionType],
        exclude_ids: Optional[List[str]] = None,
        preferred_qtype: Optional[QuestionType] = None,
    ) -> Question:
        """
        Semi-random pick among questions matching (topic, difficulty, type),
        excluding:
          - questions currently under GLOBAL cooldown
          - `exclude_ids` (questions already asked in this session/topic,
            so a retry never repeats the same question)

        If ALL matching questions (before exclude_ids) are under cooldown,
        reset cooldown for that whole matching set and re-pick.
        """
        exclude_ids = exclude_ids or []
        matches = self._match(topic, difficulty, qtype)

        # In a mixed exam, prefer the opposite type of the preceding
        # question when it is available. This prevents random selection from
        # producing a long run of MCQs despite MSQs being in the bank.
        if qtype is None and preferred_qtype is not None:
            preferred_matches = [q for q in matches if q.question_type == preferred_qtype]
            if preferred_matches:
                matches = preferred_matches

        if not matches:
            # Should never happen: generate_exam() runs validate_coverage()
            # against this exact snapshot before the exam starts.
            raise ValueError(
                f"No questions available for topic={topic}, "
                f"difficulty={difficulty}, type={qtype.value if qtype else 'any'}. "
                f"This exam's snapshot should have been validated at generate_exam time."
            )

        available = [q for q in matches if not self.cooldown.is_under_cooldown(q.question_id)]

        if not available:
            # all matching questions are cooling down -> reset them all
            logger.info(
                "All %d question(s) for topic=%s difficulty=%s type=%s are under cooldown; resetting.",
                len(matches),
                topic,
                difficulty.value,
                qtype.value if qtype else "any",
            )
            self.cooldown.reset([q.question_id for q in matches])
            available = matches[:]

        # exclude questions already asked in this session (must differ on retry)
        candidates = [q for q in available if q.question_id not in exclude_ids]
        if not candidates:
            # every available question was already asked in this session;
            # fall back to the full available set (can't guarantee novelty
            # forever if the bank is very small for this combination)
            candidates = available

        chosen = random.choice(candidates)
        self.cooldown.mark_used(chosen.question_id)
        return chosen

    def get_by_id(self, question_id: str) -> Question:
        for q in self.questions:
            if q.question_id == question_id:
                return q
        raise ValueError(f"Question {question_id} not found in this exam's question bank")

    def get_node_id(self, topic_name: str) -> str:
        """
        ASCII-safe, stable identifier for a topic — used in log lines
        instead of the raw topic_name. topic_name is arbitrary bank
        content and can be in any language (Arabic topic names are common
        in this bank), which isn't always safe for log aggregation tools
        or terminal encodings. node_id is guaranteed to be a plain
        English/ASCII slug in the current data model (e.g. "NODE-CELL").
        Falls back to topic_name itself if no question for that topic is
        in this snapshot (shouldn't happen after validate_coverage()).
        """
        for q in self.questions:
            if q.topic_name == topic_name:
                return q.node_id
        return topic_name


# ---------------------------------------------------------------------------
# Source question repository (today: JSON file. tomorrow: could call a
# remote endpoint instead — only get_questions_for_exam()'s internals
# would need to change).
# ---------------------------------------------------------------------------
class QuestionRepository:
    """
    Access to the full question source. Nothing here does exam-time
    selection or grading anymore — that's ExamQuestionBank's job, working
    off of a snapshot returned by get_questions_for_exam().
    """

    def __init__(self, json_path: str):
        self.json_path = json_path
        self.questions: List[Question] = []
        self._load()

    def _load(self) -> None:
        import json

        with open(self.json_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        self.questions = [Question.from_dict(q) for q in raw]
        logger.info(
            "Question bank loaded: %d question(s) from %s (%d subject(s))",
            len(self.questions),
            self.json_path,
            len(self.get_catalog()),
        )

    # -----------------------------------------------------------------
    # Fetch the question set for one exam. Filters by subject + the
    # requested topics. `grade` is accepted now so the signature is ready
    # for when the real source is grade-aware (a remote endpoint keyed by
    # subject+grade); today's local JSON file has no grade field yet, so
    # it's currently a no-op filter — this is the one line that will need
    # to change, everything downstream (ExamQuestionBank, service.py)
    # already treats the result as "the" bank for this exam regardless of
    # where it came from.
    # -----------------------------------------------------------------
    def get_questions_for_exam(self, subject: str, grade: str, topics: List[str]) -> List[Question]:
        topics_set = set(topics)
        return [q for q in self.questions if q.metadata.get("subject") == subject and q.topic_name in topics_set]

    # -----------------------------------------------------------------
    # Phase 0: one-time readiness check over the WHOLE currently-loaded
    # source bank (coarse startup sanity check, not per-exam). Per-exam
    # coverage is validated separately, against the exact snapshot, in
    # AssessmentService.generate_exam() via ExamQuestionBank.validate_coverage().
    # -----------------------------------------------------------------
    def validate_full_bank_coverage(
        self, difficulties: List[Difficulty], question_types: List[QuestionType]
    ) -> List[Tuple[str, str, Difficulty, QuestionType]]:
        """
        Returns (subject, topic, difficulty, type) combinations with ZERO
        matching questions anywhere in the currently-loaded source bank.
        """
        missing = []
        for subject, topics in self.get_catalog().items():
            for topic in topics:
                for diff in difficulties:
                    for qtype in question_types:
                        if not _match_questions(self.questions, topic, diff, qtype):
                            missing.append((subject, topic, diff, qtype))
        return missing

    def validate_any_type_coverage(
        self, difficulties: List[Difficulty], question_types: List[QuestionType]
    ) -> List[Tuple[str, str, Difficulty]]:
        """Return subject/topic/difficulty triples with no allowed question type."""
        missing = []
        subject_topics = {(q.metadata.get("subject", "Uncategorized"), q.topic_name) for q in self.questions}
        for subject, topic in subject_topics:
            for difficulty in difficulties:
                if not any(
                    question.metadata.get("subject", "Uncategorized") == subject
                    and question.topic_name == topic
                    and question.difficulty_level == difficulty
                    and question.question_type in question_types
                    for question in self.questions
                ):
                    missing.append((subject, topic, difficulty))
        return missing

    def get_by_id(self, question_id: str) -> Question:
        for q in self.questions:
            if q.question_id == question_id:
                return q
        raise ValueError(f"Question {question_id} not found in bank")

    # -----------------------------------------------------------------
    # Catalog: what subjects/topics actually exist in the bank right now.
    # Lets clients (UI, other services) discover valid choices instead of
    # hard-coding them, so the bank can grow/shrink/change without any
    # code change elsewhere.
    # -----------------------------------------------------------------
    def get_catalog(self) -> Dict[str, List[str]]:
        """
        Returns {subject: [topic_name, ...]} built from whatever is
        actually in the loaded bank. `subject` is read from each
        question's metadata.subject (falls back to "Uncategorized" if a
        question predates that field). Topic order within each subject
        follows first appearance in the bank file.
        """
        catalog: Dict[str, List[str]] = {}
        for q in self.questions:
            subject = q.metadata.get("subject", "Uncategorized")
            topics = catalog.setdefault(subject, [])
            if q.topic_name not in topics:
                topics.append(q.topic_name)
        return catalog


# ---------------------------------------------------------------------------
# Session repository
# ---------------------------------------------------------------------------
class SessionRepository:
    """
    MVP session storage: plain in-memory dict.
    Swap this for SQLite/Redis/DB later without touching service.py,
    since the service only talks to this thin interface.
    """

    def __init__(self):
        self._sessions: Dict[str, ExamSession] = {}

    def save(self, session: ExamSession) -> None:
        self._sessions[session.exam_id] = session

    def get(self, exam_id: str) -> Optional[ExamSession]:
        return self._sessions.get(exam_id)

    def exists(self, exam_id: str) -> bool:
        return exam_id in self._sessions


# ---------------------------------------------------------------------------
# Singletons (process-wide, in-memory) + FastAPI dependency getters
# ---------------------------------------------------------------------------
_question_repository: Optional[QuestionRepository] = None
_session_repository: Optional[SessionRepository] = None
_cooldown_registry: Optional[CooldownRegistry] = None


def get_question_repository() -> QuestionRepository:
    """FastAPI dependency: one shared QuestionRepository per process."""
    global _question_repository
    if _question_repository is None:
        import os

        bank_path = settings.question_bank_path or os.environ.get("QUESTION_BANK_PATH") or str(DEFAULT_BANK_PATH)
        _question_repository = QuestionRepository(bank_path)
    return _question_repository


def get_session_repository() -> SessionRepository:
    """FastAPI dependency: one shared SessionRepository per process."""
    global _session_repository
    if _session_repository is None:
        _session_repository = SessionRepository()
    return _session_repository


def get_cooldown_registry() -> CooldownRegistry:
    """FastAPI dependency: one shared, GLOBAL CooldownRegistry per process.
    Deliberately independent of any single exam's ExamQuestionBank so that
    cooldown history persists across different students and different
    exams, even though each exam now works off its own question snapshot."""
    global _cooldown_registry
    if _cooldown_registry is None:
        _cooldown_registry = CooldownRegistry()
    return _cooldown_registry
