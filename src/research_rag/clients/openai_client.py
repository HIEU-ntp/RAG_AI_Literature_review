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


def embed_texts(texts: list[str]) -> list[list[float]]:
    client = get_openai_client()
    resp = client.embeddings.create(model=settings.openai_embedding_model, input=texts)
    return [item.embedding for item in resp.data]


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


def extract_keywords(search_query: str) -> list[str]:
    if not settings.openai_api_key:
        return search_query.lower().split()
    
    client = get_openai_client()
    prompt = (
        "You are a keyword extraction assistant. "
        "Extract 5-15 important research keywords from the user's query. "
        "Return ONLY a JSON array of strings, nothing else. "
        "Focus on: research topics, methods, technologies, concepts. "
        "Ignore stopwords, articles, and generic words."
    )
    user_text = f"User's search query:\n{search_query}"
    
    resp = client.chat.completions.create(
        model=settings.openai_chat_model,
        messages=[
            {"role": "system", "content": prompt},
            {"role": "user", "content": user_text},
        ],
        temperature=0.2,
    )
    
    content = (resp.choices[0].message.content or "").strip()
    import json
    try:
        keywords = json.loads(content)
        if isinstance(keywords, list):
            return [str(k).lower().strip() for k in keywords if str(k).strip()]
    except json.JSONDecodeError:
        pass
    return []


def generate_literature_review(topic_title: str, topic_description: str, papers: list[dict]) -> str:
    if not settings.openai_api_key:
        lines = [
            f"Literature review draft for: {topic_title}",
            "",
            "OpenAI key is missing, so this is a metadata-only outline.",
        ]
        for paper in papers:
            lines.append(f"- {paper.get('title', '')} ({paper.get('year', '')})")
        return "\n".join(lines).strip()

    client = get_openai_client()
    prompt = (
        "You are writing a concise literature review for a student. "
        "Use only the provided saved papers. Do not invent citations. "
        "Write in an academic but readable style with section headings."
    )

    paper_blocks = []
    for index, paper in enumerate(papers, start=1):
        fulltext_snippets = "\n".join(paper.get('fulltext_snippets', [])[:3])
        paper_blocks.append(
            f"Paper {index}:\n"
            f"Title: {paper.get('title', '')}\n"
            f"Authors: {paper.get('authors', '')}\n"
            f"Year: {paper.get('year', '')}\n"
            f"Venue: {paper.get('venue', '')}\n"
            f"Relevance summary: {paper.get('relevance_summary', '')}\n"
            f"Abstract: {paper.get('abstract', '')}\n"
            f"Fulltext snippets: {fulltext_snippets}\n"
        )

    user_text = (
        f"Topic title:\n{topic_title}\n\n"
        f"Topic description:\n{topic_description}\n\n"
        f"Saved papers ({len(papers)}):\n\n"
        + "\n".join(paper_blocks)
        + "\n\nWrite a literature review of about 5-8 paragraphs. "
        "Include: (1) the main themes, (2) agreement and disagreement across papers, "
        "(3) gaps or open problems, and (4) a short concluding synthesis."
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
