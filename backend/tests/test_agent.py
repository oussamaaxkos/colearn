from types import SimpleNamespace

import agent


def test_short_follow_up_retrieval_uses_recent_student_questions():
    history = [
        {"question": "How does print use sep?", "answer": "It separates each argument."},
        {"question": "Why does sep='_' add underscores?", "answer": "It joins the values."},
    ]

    query = agent.build_retrieval_query("Could you clarify?", history)

    assert query.startswith("Could you clarify?")
    assert "How does print use sep?" in query
    assert "Why does sep='_' add underscores?" in query


def test_self_contained_question_does_not_get_diluted_by_old_topic():
    history = [
        {"question": "Explain the old topic.", "answer": "An unrelated explanation."},
    ]
    question = (
        "Please explain how Python dictionaries store key-value pairs, how keys are "
        "looked up, and what happens when I assign a new value to an existing key."
    )

    assert agent.build_retrieval_query(question, history) == question


def test_give_hint_sends_recent_turns_before_the_current_question(monkeypatch):
    history = [
        {"question": "How does print use sep?", "answer": "It separates each argument."},
    ]
    captured = {}

    def create(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content='{"answer":"Clear explanation","suggest_teacher":true,"suggestion_reason":"The student has asked for repeated clarification."}'
                    )
                )
            ]
        )

    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    monkeypatch.setattr(agent, "Groq", lambda: client)

    answer = agent.give_hint("Could you clarify?", ["print extract"], history)

    assert answer == {
        "answer": "Clear explanation",
        "suggest_teacher": True,
        "suggestion_reason": "The student has asked for repeated clarification.",
    }
    assert captured["messages"][1] == {
        "role": "user",
        "content": "How does print use sep?",
    }
    assert captured["messages"][2] == {
        "role": "assistant",
        "content": "It separates each argument.",
    }
    assert captured["messages"][3] == {
        "role": "user",
        "content": "Could you clarify?",
    }


def test_give_hint_falls_back_without_suggesting_teacher_for_plain_text(monkeypatch):
    def create(**kwargs):
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content="A clear course explanation")
                )
            ]
        )

    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    monkeypatch.setattr(agent, "Groq", lambda: client)

    assert agent.give_hint("Explain it", ["course extract"], []) == {
        "answer": "A clear course explanation",
        "suggest_teacher": False,
        "suggestion_reason": "",
    }


def test_rerank_course_candidates_sorts_valid_llm_scores(monkeypatch):
    candidates = [
        {"course_id": 7, "title": "Python", "evidence": "Python syntax"},
        {"course_id": 8, "title": "Databases", "evidence": "SQL tables"},
    ]

    def create(**kwargs):
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content='{"scores":[{"course_id":8,"score":91},{"course_id":7,"score":35}]}'
                    )
                )
            ]
        )

    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    monkeypatch.setattr(agent, "Groq", lambda: client)

    ranked = agent.rerank_course_candidates("Explain SQL tables", candidates)

    assert [candidate["course_id"] for candidate in ranked] == [8, 7]
    assert [candidate["llm_score"] for candidate in ranked] == [91, 35]


def test_rerank_course_candidates_rejects_incomplete_or_invalid_scores(monkeypatch):
    candidates = [
        {"course_id": 7, "title": "Python"},
        {"course_id": 8, "title": "Databases"},
    ]

    def create(**kwargs):
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content='{"scores":[{"course_id":7,"score":100}]}'
                    )
                )
            ]
        )

    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    monkeypatch.setattr(agent, "Groq", lambda: client)

    assert agent.rerank_course_candidates("Explain SQL", candidates) is None


def test_course_match_confidence_requires_a_high_score_and_clear_margin():
    assert agent.is_confident_course_match(
        [{"llm_score": 90}, {"llm_score": 70}]
    )
    assert agent.is_confident_course_match([{"llm_score": 80}])
    assert not agent.is_confident_course_match([{"llm_score": 79}])
    assert not agent.is_confident_course_match(
        [{"llm_score": 79}, {"llm_score": 60}]
    )
    assert not agent.is_confident_course_match(
        [{"llm_score": 90}, {"llm_score": 80}]
    )
