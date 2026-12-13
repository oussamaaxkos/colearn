from groq import Groq

PROMPT = """You are a tutor. Use only the course extracts below.
Give one short hint or a guiding question, never the full solution.
If the extracts don't cover the question, say so.
IMPORTANT: reply only in the language of the student's question,
even if the extracts are in another language."""

def give_hint(question, chunks):
    extracts = "\n---\n".join(chunks)
    response = Groq().chat.completions.create(
        model="openai/gpt-oss-120b",
        messages=[
            {"role": "system", "content": f"{PROMPT}\n\nExtracts:\n{extracts}"},
            {"role": "user", "content": question},
        ],
    )
    return response.choices[0].message.content