import pytest

from policy import AI_DELEGATION, SHARED_CONTROL, TEACHER_CONTROL, review_reason


@pytest.mark.parametrize("recent_help", [0, 1, 2, 10])
def test_teacher_control_always_requires_review(recent_help):
    assert review_reason(TEACHER_CONTROL, recent_help) == "teacher control"


@pytest.mark.parametrize("recent_help", [0, 1])
def test_shared_control_allows_hints_below_help_limit(recent_help):
    assert review_reason(SHARED_CONTROL, recent_help) is None


def test_shared_control_requires_review_at_help_limit():
    assert review_reason(SHARED_CONTROL, 2) == "2 help requests in 24 hours"


def test_ai_delegation_allows_hints_regardless_of_help_count():
    assert review_reason(AI_DELEGATION, 100) is None
