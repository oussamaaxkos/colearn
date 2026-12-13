"""Delegation rules. No LLM and no database here, so they are easy to test and explain."""

TEACHER_CONTROL, SHARED_CONTROL, AI_DELEGATION = 1, 2, 3
HELP_LIMIT = 2  # help requests in the last 24 hours


def review_reason(level, recent_help):
    """Return why the hint must wait for the teacher, or None to show it now."""
    if level == TEACHER_CONTROL:
        return "teacher control"
    if level == SHARED_CONTROL and recent_help >= HELP_LIMIT:
        return f"{recent_help} help requests in 24 hours"
    return None