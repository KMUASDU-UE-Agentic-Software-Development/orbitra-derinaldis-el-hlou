"""notfound.py — how the agent says "not found" (PROVIDED).

The agent's instructions make it START such answers with NOT_FOUND_SENTENCE. When the gate
is closed, retrieve() returns no chunk, rag_search says so, and the agent answers with it.
"""

NOT_FOUND_SENTENCE = "Not found in the knowledge base."


def is_not_found(answer: str | None) -> bool:
    return (answer or "").strip().lower().startswith(NOT_FOUND_SENTENCE.lower())
