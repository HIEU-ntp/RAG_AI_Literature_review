from __future__ import annotations

import json
import time
from typing import Any

from openai import OpenAI

from ..services.paper_context import build_llm_paper_context
from ..settings import settings


def get_openai_client() -> OpenAI:
    if not settings.openai_api_key:
        raise RuntimeError("OPENAI_API_KEY is not configured")
    return OpenAI(api_key=settings.openai_api_key)


def parse_json_object(raw: str) -> dict:
    raw = (raw or "").strip()
    try:
        out = json.loads(raw)
        return out if isinstance(out, dict) else {}
    except json.JSONDecodeError:
        start = raw.find("{")
        end = raw.rfind("}")
        if start >= 0 and end > start:
            out = json.loads(raw[start : end + 1])
            return out if isinstance(out, dict) else {}
        raise


def _fallback_query_from_paper_profile_json(paper_profile_json: str | None) -> str:
    try:
        data = json.loads(paper_profile_json or "{}")
    except Exception:
        data = {}

    parts: list[str] = []

    for key in ("title", "problem", "task", "domain"):
        value = str(data.get(key) or "").strip()
        if value:
            parts.append(value)

    for key in ("methods", "datasets", "metrics", "baselines", "key_terms"):
        values = data.get(key) or []
        if isinstance(values, list):
            for item in values[:4]:
                item_s = str(item).strip()
                if item_s:
                    parts.append(item_s)

    suggestions = data.get("search_intent_suggestions") or []
    if isinstance(suggestions, list):
        for item in suggestions[:2]:
            item_s = str(item).strip()
            if item_s:
                parts.append(item_s)

    text = " ".join(parts).strip()
    return text[:300] or "academic literature search"


def chat_json(
    *,
    system_prompt: str,
    user_text: str,
    model: str | None = None,
    temperature: float | None = None,
) -> tuple[dict, dict]:
    selected_model = model or settings.openai_review_model

    if not settings.openai_api_key:
        return {}, {
            "model": selected_model,
            "error": "OPENAI_API_KEY missing",
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "latency_ms": 0,
        }

    try:
        client = get_openai_client()
        start = time.time()

        resp = client.chat.completions.create(
            model=selected_model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_text},
            ],
            temperature=settings.openai_review_temperature if temperature is None else temperature,
            response_format={"type": "json_object"},
        )

        latency_ms = int((time.time() - start) * 1000)
        content = (resp.choices[0].message.content or "").strip()
        try:
            parsed = parse_json_object(content)
        except (json.JSONDecodeError, ValueError):
            parsed = {}

        usage = {
            "model": selected_model,
            "latency_ms": latency_ms,
            "prompt_tokens": getattr(resp.usage, "prompt_tokens", 0) if resp.usage else 0,
            "completion_tokens": getattr(resp.usage, "completion_tokens", 0) if resp.usage else 0,
            "total_tokens": getattr(resp.usage, "total_tokens", 0) if resp.usage else 0,
            "raw_content": content[:4000],
        }
        return parsed, usage
    except Exception as exc:
        return {}, {
            "model": selected_model,
            "error": str(exc)[:2000],
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "latency_ms": 0,
        }


def chat_text(
    *,
    system_prompt: str,
    user_text: str,
    model: str | None = None,
    temperature: float | None = None,
) -> tuple[str, dict]:
    selected_model = model or settings.openai_review_model

    if not settings.openai_api_key:
        return "", {
            "model": selected_model,
            "error": "OPENAI_API_KEY missing",
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "latency_ms": 0,
        }

    try:
        client = get_openai_client()
        start = time.time()

        resp = client.chat.completions.create(
            model=selected_model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_text},
            ],
            temperature=settings.openai_review_temperature if temperature is None else temperature,
        )

        latency_ms = int((time.time() - start) * 1000)
        content = (resp.choices[0].message.content or "").strip()

        usage = {
            "model": selected_model,
            "latency_ms": latency_ms,
            "prompt_tokens": getattr(resp.usage, "prompt_tokens", 0) if resp.usage else 0,
            "completion_tokens": getattr(resp.usage, "completion_tokens", 0) if resp.usage else 0,
            "total_tokens": getattr(resp.usage, "total_tokens", 0) if resp.usage else 0,
        }
        return content, usage
    except Exception as exc:
        return "", {
            "model": selected_model,
            "error": str(exc)[:2000],
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "latency_ms": 0,
        }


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


def extract_keywords(search_query: str, top_k: int = 10) -> list[str]:
    if not search_query or not search_query.strip():
        return []
    
    try:
        response = _call_openai(
            [
                {"role": "system", "content": "You are a keyword extraction assistant. Extract the most important research keywords and phrases from the given text. Return ONLY a JSON array of strings, nothing else."},
                {"role": "user", "content": f"Extract {top_k} important keywords/phrases from this research query:\n\n{search_query}\n\nReturn as JSON array like: [\"keyword1\", \"keyword2\", ...]"}
            ],
            model="gpt-4o-mini",
            temperature=0.3,
        )
        
        import json
        import re
        
        json_match = re.search(r'\[.*\]', response, re.DOTALL)
        if json_match:
            keywords = json.loads(json_match.group())
            if isinstance(keywords, list):
                return [str(k).strip() for k in keywords if k][:top_k]
        
        fallback = [w.strip() for w in search_query.split() if len(w.strip()) > 2][:top_k]
        return fallback
        
    except Exception:
        fallback = [w.strip() for w in search_query.split() if len(w.strip()) > 2][:top_k]
        return fallback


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


def enhance_review(topic_title: str, topic_description: str, user_review: str) -> str:
    """Enhance user's review while preserving their additions - fix grammar, wrong ideas, contradictions, and improve clarity."""
    if not settings.openai_api_key:
        return user_review
    
    client = get_openai_client()
    prompt = (
        "You are an academic writing assistant helping a student improve their literature review. "
        "Your job is to: "
        "1. Keep all the user's original content that is CORRECT "
        "2. FIX any grammar, spelling, or factual errors "
        "3. IDENTIFY AND FIX any wrong ideas, misconceptions, or CONTRADICTIONS in the user's writing "
        "   - If the user writes something that contradicts their earlier point, REMOVE the contradiction "
        "   - If the user writes wrong information about the topic, CORRECT it "
        "   - If the user makes a claim that doesn't make sense, FIX it to be logical "
        "4. Make sure all statements are coherent and consistent "
        "5. Maintain the user's voice and main ideas that are correct "
        "IMPORTANT: If you find contradictions or wrong ideas, you MUST fix them by removing or rewriting the incorrect part. "
        "Return ONLY the enhanced review, nothing else."
    )
    user_text = (
        f"Topic title: {topic_title}\n\n"
        f"Topic description: {topic_description}\n\n"
        f"User's review:\n{user_review}"
    )
    
    resp = client.chat.completions.create(
        model=settings.openai_chat_model,
        messages=[
            {"role": "system", "content": prompt},
            {"role": "user", "content": user_text},
        ],
        temperature=0.3,
    )
    return (resp.choices[0].message.content or "").strip()


def build_query_plan(
    *,
    topic_title: str,
    topic_description: str,
    original_query: str | None,
    clarifying_answers: dict[str, Any] | None = None,
    relation_types: list[str] | None = None,
    max_query_variants: int = 8,
    search_mode: str = "llm_text",
    paper_profile_json: str = "",
    include_original_variant: bool = True,
) -> dict:
    """Call LLM to generate structured query plan with research intent and query variants."""
    original_query_clean = (original_query or "").strip()

    if not settings.openai_api_key:
        fallback_query = original_query_clean or _fallback_query_from_paper_profile_json(paper_profile_json)
        fallback_type = "original" if include_original_variant and original_query_clean else "paper_profile"
        return {
            "plan_id": "fallback-plan",
            "research_intent": {
                "primary_goal": fallback_query,
                "problem_scope": topic_description,
                "key_terms": fallback_query.split()[:8],
                "facets": [],
            },
            "clarifying_questions": [],
            "query_variants": [
                {
                    "query": fallback_query,
                    "type": fallback_type,
                    "priority": 1.0 if fallback_type == "original" else 0.9,
                    "rationale": (
                        "Original user query"
                        if fallback_type == "original"
                        else "Fallback query generated from uploaded paper profile context"
                    ),
                    "avoid": [],
                }
            ],
            "confidence": 0.5,
            "warnings": ["LLM query planning unavailable; using fallback plan."],
        }

    client = get_openai_client()

    if include_original_variant and original_query_clean:
        original_rule = (
            "The first query variant must preserve the original user query with type=\"original\".\n"
            "Other variants should be complementary angles, not near-duplicates.\n"
        )
    else:
        original_rule = (
            "No original user query was provided. Generate all query variants from the uploaded paper profile.\n"
            "Do not create a type=\"original\" variant.\n"
            "The first variant should target papers addressing the same research problem/task as the uploaded paper.\n"
            "Other variants should target methods, datasets, baselines, limitations, recent extensions, and survey/background as relevant.\n"
        )

    system_prompt = (
        "You are a conservative academic search query planner.\n"
        "Do not invent datasets, methods, authors, or benchmark names unless they appear in the "
        "user query, topic description, clarifying answers, or provided paper profile.\n"
        f"{original_rule}"
        "Generate multiple focused query variants; avoid vague queries like 'AI research'.\n"
        "If uncertain, add clarifying_questions instead of inventing specificity.\n"
        "Return exactly one valid JSON object. No markdown fences. No text outside JSON.\n"
        "Give every clarifying_questions entry a stable unique id string; never reuse ids.\n"
        "Treat user clarifying answers as authoritative; do not contradict them when generating variants.\n"
        "Keep query_variants short and distinct.\n"
        "When a paper profile is present, align variants with requested relation types without inventing paper-specific facts.\n\n"
        "Clarifying question rules:\n"
        "- If the search direction cannot be selected confidently, create a clarifying question and set required=true.\n"
        "- If a question is only helpful but not necessary, set required=false.\n"
        "- Do not ask more than 3 clarifying questions.\n"
        "- Prefer multiple-choice questions when possible.\n"
        "- Each question must include a short reason explaining why the answer changes the search strategy.\n\n"
        "Query variant rules:\n"
        "- Generate short academic search queries, preferably 5–14 words.\n"
        "- Do not create very long queries by concatenating all keywords.\n"
        "- Avoid hallucinated datasets, methods, metrics, author names, or benchmark names.\n"
        "- If using a paper profile, generate variants for relation types such as same_problem, same_method, "
        "same_dataset, improve_limitation, compare_baseline, survey_background, recent_extensions, and opposite_or_contrastive when relevant.\n"
        "- If uncertain, ask a clarifying question instead of inventing specificity."
    )
    
    clarifying_answers_json = json.dumps(clarifying_answers or {}, ensure_ascii=False)
    relation_types_json = json.dumps(relation_types or [], ensure_ascii=False)
    
    paper_block = ""
    if paper_profile_json and paper_profile_json.strip() not in ("", "{}"):
        paper_block = (
            f"CURRENT PAPER PROFILE (JSON):\n{paper_profile_json}\n\n"
            "When this profile is present, generate variants explicitly tied to the paper. "
            "Respect relation types for same_problem, same_method, same_dataset, improve_limitation, "
            "compare_baseline, survey_background, recent_extensions, opposite_or_contrastive.\n\n"
        )

    query_block = (
        f"User research description / search query: {original_query_clean}\n\n"
        if original_query_clean
        else "User research description / search query: NONE PROVIDED. Use the uploaded paper profile as the primary search intent.\n\n"
    )

    user_prompt = (
        f"Search mode: {search_mode}\n\n"
        f"Topic title: {topic_title}\n\n"
        f"Topic description: {topic_description}\n\n"
        f"{query_block}"
        f"{paper_block}"
        f"User clarifying answers, if any:\n{clarifying_answers_json}\n\n"
        f"Requested relation types:\n{relation_types_json}\n\n"
        f"Produce a JSON object with this exact schema:\n"
        f'{{\n'
        f'  "plan_id": "unique-id",\n'
        f'  "research_intent": {{\n'
        f'    "primary_goal": "main research goal",\n'
        f'    "problem_scope": "scope of the problem",\n'
        f'    "key_terms": ["term1", "term2"],\n'
        f'    "facets": [{{"name": "facet1", "importance": 0.8, "keywords": ["kw1"]}}]\n'
        f'  }},\n'
        f'  "clarifying_questions": [{{"id": "q1", "question": "text", "reason": "", "options": [], '
        f'"required": false, "expected_answer_type": "free_text"}}],\n'
        f'  "query_variants": [{{"query": "search query", "type": "expanded", "priority": 0.9, "rationale": "why", "avoid": []}}],\n'
        f'  "confidence": 0.8,\n'
        f'  "warnings": []\n'
        f'}}\n\n'
        f"Rules:\n"
        f"- Generate at most {max_query_variants} query variants.\n"
        f"- Each query must be concise, search-engine friendly, and less than 18 words.\n"
        f"- Avoid very long natural language questions as queries.\n"
        f"- Use quoted phrases only for important exact terms.\n"
        f"- Do not invent datasets or method names not present in the context unless they are generic task names.\n"
        f"- Include at least one broad query and one method/problem-specific query.\n"
        f"- If intent is ambiguous, include 1-3 clarifying questions.\n"
        f"- If user answers are sufficient, do not include required clarifying questions."
    )
    
    resp = client.chat.completions.create(
        model=settings.openai_chat_model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.3,
    )
    
    content = (resp.choices[0].message.content or "").strip()
    
    # Remove markdown code block if present
    if content.startswith("```"):
        content = content.split("```")[1]
        if content.startswith("json"):
            content = content[4:]
        content = content.strip()
    
    try:
        plan_dict = parse_json_object(content)
        return plan_dict
    except (json.JSONDecodeError, ValueError) as e:
        fallback_query = original_query_clean or _fallback_query_from_paper_profile_json(paper_profile_json)
        fallback_type = "original" if include_original_variant and original_query_clean else "paper_profile"
        return {
            "plan_id": "fallback-parse-error",
            "research_intent": {
                "primary_goal": fallback_query,
                "problem_scope": topic_description,
                "key_terms": fallback_query.split()[:8],
                "facets": [],
            },
            "clarifying_questions": [],
            "query_variants": [
                {
                    "query": fallback_query,
                    "type": fallback_type,
                    "priority": 1.0 if fallback_type == "original" else 0.9,
                    "rationale": (
                        "Original user query (fallback due to parsing error)"
                        if fallback_type == "original"
                        else "Fallback query generated from uploaded paper profile context"
                    ),
                    "avoid": [],
                }
            ],
            "confidence": 0.3,
            "warnings": [f"LLM response parsing failed: {str(e)}"],
        }


def extract_paper_profile(
    *,
    topic_title: str,
    topic_description: str,
    filename: str,
    pdf_text: str,
) -> dict:
    """Extract structured paper profile from PDF text."""
    if not settings.openai_api_key:
        return {
            "title": filename,
            "abstract": "",
            "problem": "",
            "task": "",
            "methods": [],
            "datasets": [],
            "baselines": [],
            "limitations": [],
            "key_terms": [],
            "search_intent_suggestions": [],
        }

    client = get_openai_client()
    
    pdf_text_truncated = build_llm_paper_context(pdf_text, max_chars=30000)
    if not pdf_text_truncated or len(pdf_text_truncated.strip()) < 80:
        pdf_text_truncated = (pdf_text or "")[:30000]
    
    system_prompt = (
        "You are an academic paper analysis assistant.\n\n"
        "Your job is to extract a factual paper profile from the provided PDF text. "
        "You must only use evidence from the provided text. If a field is unknown, "
        "return an empty string or empty list. Do not invent missing metadata. "
        "Do not summarize beyond what is supported by the text.\n\n"
        "Return only valid JSON. Do not use markdown fences."
    )
    
    user_prompt = (
        f"Topic title: {topic_title}\n\n"
        f"Topic description: {topic_description}\n\n"
        f"Filename: {filename}\n\n"
        f"Extracted PDF text:\n{pdf_text_truncated}\n\n"
        f"Return JSON with this exact schema:\n"
        f'{{\n'
        f'  "title": "",\n'
        f'  "abstract": "",\n'
        f'  "problem": "",\n'
        f'  "task": "",\n'
        f'  "methods": [],\n'
        f'  "datasets": [],\n'
        f'  "baselines": [],\n'
        f'  "limitations": [],\n'
        f'  "key_terms": [],\n'
        f'  "contributions": [],\n'
        f'  "future_work": [],\n'
        f'  "related_work_seeds": [],\n'
        f'  "search_intent_suggestions": [],\n'
        f'  "domain": "",\n'
        f'  "metrics": [],\n'
        f'  "abstract_summary": "",\n'
        f'  "confidence": 0.0\n'
        f'}}\n\n'
        f"Rules:\n"
        f"- Extract title from the paper (from the PDF).\n"
        f"- Extract or paraphrase abstract if available.\n"
        f"- Extract problem statement or research question if clearly stated.\n"
        f"- Extract task/objective if distinct from problem.\n"
        f"- List methods, datasets, baselines, and limitations explicitly mentioned.\n"
        f"- Extract key terms from the paper's content.\n"
        f"- Suggest 2-3 search intents to find related work (e.g., 'papers addressing same problem', 'alternative methods')."
    )
    
    resp = client.chat.completions.create(
        model=settings.openai_chat_model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.2,
    )
    
    content = (resp.choices[0].message.content or "").strip()
    
    # Remove markdown code block if present
    if content.startswith("```"):
        content = content.split("```")[1]
        if content.startswith("json"):
            content = content[4:]
        content = content.strip()
    
    try:
        return parse_json_object(content)
    except (json.JSONDecodeError, ValueError):
        return {
            "title": filename,
            "abstract": "",
            "problem": "",
            "task": "",
            "methods": [],
            "datasets": [],
            "baselines": [],
            "limitations": [],
            "key_terms": [],
            "search_intent_suggestions": [],
        }
