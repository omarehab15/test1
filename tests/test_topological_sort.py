import pytest

from app.assessment.service import _topological_sort_topics


def test_respects_prerequisite_edges():
    topics = ["Multiplication", "Addition"]
    edges = [("Addition", "Multiplication")]
    order = _topological_sort_topics(topics, edges, tie_breaker_order={})
    assert order == ["Addition", "Multiplication"]


def test_tie_breaker_orders_parallel_topics():
    topics = ["Geometry", "Algebra", "Statistics"]
    # no edges at all -> everything is "parallel", tie_breaker decides order
    order = _topological_sort_topics(
        topics, edges=[], tie_breaker_order={"Statistics": 0, "Algebra": 1, "Geometry": 2}
    )
    assert order == ["Statistics", "Algebra", "Geometry"]


def test_tie_breaker_only_applies_among_ready_topics():
    # B depends on A, so A must come first regardless of tie_breaker_order
    # ranking B before A.
    topics = ["A", "B", "C"]
    edges = [("A", "B")]
    order = _topological_sort_topics(topics, edges, tie_breaker_order={"B": 0, "C": 1, "A": 2})
    assert order.index("A") < order.index("B")
    assert set(order) == {"A", "B", "C"}


def test_cycle_raises_value_error():
    topics = ["A", "B"]
    edges = [("A", "B"), ("B", "A")]
    with pytest.raises(ValueError, match="Cycle detected"):
        _topological_sort_topics(topics, edges, tie_breaker_order={})


def test_disconnected_missing_topic_raises_value_error():
    # An edge referencing a topic not in `topics` creates an in-degree entry
    # that can never be satisfied from within `topics`.
    topics = ["A"]
    edges = [("Ghost", "A")]
    with pytest.raises(ValueError):
        _topological_sort_topics(topics, edges, tie_breaker_order={})
