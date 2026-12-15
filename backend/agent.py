import json
from typing import TypedDict

from groq import Groq


class ConversationTurn(TypedDict):
    question: str
    answer: str


class AgentHint(TypedDict):
    answer: str
    suggest_teacher: bool
    suggestion_reason: str


CONVERSATION_HISTORY_LIMIT = 4


PROMPT = """You are a course tutor. Use the course extracts as the source for course facts.
Use recent conversation only to understand follow-up references; if the current question clearly changes topic, treat it as new.
When asked to clarify or explain a concept, give a clear, concise explanation grounded in the extracts.
For problem-solving requests, give one short hint or guiding question instead of the full solution.
If the question is still unclear after using the conversation and extracts, ask one focused clarifying question instead of apologizing.
Reply in the language of the latest substantive student message. If the current message has no language cues, use recent student messages, not the language of the extracts.
Assess whether the student would benefit from a teacher. Suggest a teacher only when the recent conversation shows repeated confusion, an unresolved misconception, or a question that needs human judgment or individual explanation.
Do not suggest a teacher for one routine first question.
Return a JSON object with exactly these keys: answer, suggest_teacher, suggestion_reason.
answer must be a string. suggest_teacher must be true or false. suggestion_reason must be a short string; use an empty string when suggest_teacher is false."""


def build_retrieval_query(question: str, history: list[ConversationTurn]) -> str:
    current_question = question.strip()
    if not history or len(current_question) >= 120:
        return current_question

    previous_questions = [
        turn["question"].strip()[:400]
        for turn in history[-2:]
        if turn["question"].strip()
    ]
    return "\n".join([current_question, *previous_questions])[:1400]


def give_hint(
    question: str,
    chunks: list[str],
    history: list[ConversationTurn] | None = None,
) -> AgentHint:
    extracts = "\n---\n".join(chunks)
    messages = [
        {"role": "system", "content": f"{PROMPT}\n\nCourse extracts:\n{extracts}"},
    ]
    for turn in (history or [])[-CONVERSATION_HISTORY_LIMIT:]:
        previous_question = turn["question"].strip()
        if previous_question:
            messages.append({"role": "user", "content": previous_question[:1200]})
        previous_answer = turn["answer"].strip()
        if previous_answer:
            messages.append({"role": "assistant", "content": previous_answer[:1200]})
    messages.append({"role": "user", "content": question})

    response = Groq().chat.completions.create(
        model="openai/gpt-oss-120b",
        messages=messages,
        response_format={"type": "json_object"},
    )
    content = response.choices[0].message.content.strip()
    try:
        parsed = json.loads(content)
        answer = str(parsed.get("answer", "")).strip()
        suggest_teacher = parsed.get("suggest_teacher") is True
        suggestion_reason = str(parsed.get("suggestion_reason", "")).strip()
        if answer:
            return {
                "answer": answer,
                "suggest_teacher": suggest_teacher,
                "suggestion_reason": suggestion_reason if suggest_teacher else "",
            }
    except (json.JSONDecodeError, AttributeError, TypeError):
        pass

    fallback = content
    if content.startswith("```"):
        lines = content.splitlines()
        if len(lines) >= 3:
            fallback = "\n".join(lines[1:-1]).strip()
    return {
        "answer": fallback,
        "suggest_teacher": False,
        "suggestion_reason": "",
    }