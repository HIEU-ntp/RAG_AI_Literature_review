from __future__ import annotations

from openai import OpenAI

from ..settings import settings


def get_openai_client() -> OpenAI:
    if not settings.openai_api_key:
        raise RuntimeError("OPENAI_API_KEY is not configured")
    return OpenAI(api_key=settings.openai_api_key)


def embed_text(text: str) -> list[float]:
    client = get_openai_client()
    resp = client.embeddings.create(model=settings.openai_embedding_model, input=text)
    return resp.data[0].embedding


def summarize_relevance(topic_description: str, paper_title: str, paper_abstract: str) -> str:
    if not settings.openai_api_key:
        return "OpenAI key is missing; showing metadata-only relevance."

    client = get_openai_client()
    prompt = (
        "You are helping a student shortlist research papers. "
        "Explain in 2 concise sentences why this paper is relevant to the topic."
    )
    user_text = (
        f"Topic:\n{topic_description}\n\n"
        f"Paper title:\n{paper_title}\n\n"
        f"Paper abstract:\n{paper_abstract}"
    )
    resp = client.chat.completions.create(
        model=settings.openai_chat_model,
        messages=[
            {"role": "system", "content": prompt},
            {"role": "user", "content": user_text},
        ],
        temperature=0.2,
    )
    return (resp.choices[0].message.content or "").strip()
