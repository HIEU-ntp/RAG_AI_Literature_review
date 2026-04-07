import os

import requests
import streamlit as st


def resolve_api_base() -> str:
    env_value = os.getenv("API_BASE", "").strip()
    if env_value:
        return env_value

    try:
        secrets_value = st.secrets.get("API_BASE", "").strip()
        if secrets_value:
            return secrets_value
    except Exception:
        pass

    return "http://localhost:8000"


API_BASE = resolve_api_base()


def auth_headers() -> dict:
    token = st.session_state.get("token", "")
    if not token:
        return {}
    return {"Authorization": f"Bearer {token}"}


def call_api(method: str, path: str, payload: dict | None = None, params: dict | None = None):
    url = f"{API_BASE}{path}"
    resp = requests.request(
        method,
        url,
        headers=auth_headers(),
        json=payload,
        params=params,
        timeout=30,
    )
    if resp.status_code >= 400:
        st.error(f"API error {resp.status_code}: {resp.text}")
        return None
    return resp.json()


st.set_page_config(page_title="Research Topic Recommender", layout="wide")
st.title("Research Topic Recommender (RAG)")

if "token" not in st.session_state:
    st.session_state.token = ""

if not st.session_state.token:
    st.subheader("Authentication")
    mode = st.radio("Choose action", ["Login", "Register"], horizontal=True)
    email = st.text_input("Email")
    password = st.text_input("Password", type="password")

    if mode == "Register":
        full_name = st.text_input("Full name")
        if st.button("Create account"):
            payload = {"email": email, "password": password, "full_name": full_name}
            data = call_api("POST", "/auth/register", payload=payload)
            if data:
                st.session_state.token = data["access_token"]
                st.rerun()
    else:
        if st.button("Login"):
            payload = {"email": email, "password": password}
            data = call_api("POST", "/auth/login", payload=payload)
            if data:
                st.session_state.token = data["access_token"]
                st.rerun()

    st.stop()

if st.button("Logout"):
    st.session_state.token = ""
    st.rerun()

st.subheader("Your research topics")
col1, col2 = st.columns(2)
with col1:
    topic_title = st.text_input("Topic title")
with col2:
    topic_desc = st.text_input("Topic description")
if st.button("Create topic"):
    created = call_api(
        "POST",
        "/topics",
        payload={"title": topic_title, "description": topic_desc},
    )
    if created:
        st.success("Topic created")

topics = call_api("GET", "/topics") or []
if not topics:
    st.info("Create your first topic to start searching.")
    st.stop()

topic_map = {f"{t['id']} - {t['title']}": t for t in topics}
selected_label = st.selectbox("Select topic", list(topic_map.keys()))
selected_topic = topic_map[selected_label]

tab_search, tab_reading = st.tabs(["Semantic Search", "Reading List"])

with tab_search:
    st.write("Search from library catalog + Semantic Scholar + arXiv")
    query = st.text_input("Describe your research task in natural language")
    top_k = st.slider("Top papers", min_value=5, max_value=30, value=10, step=1)

    if st.button("Run search") and query.strip():
        data = call_api(
            "POST",
            "/search",
            payload={"topic_id": selected_topic["id"], "query": query, "top_k": top_k},
        )
        if data:
            st.session_state.latest_results = data.get("results", [])

    for idx, item in enumerate(st.session_state.get("latest_results", []), start=1):
        st.markdown(f"### {idx}. {item['title']}")
        st.write(f"Provider: {item['provider']} | Score: {item['relevance_score']:.4f}")
        st.write(f"Authors: {item.get('authors', '')}")
        st.write(f"Year: {item.get('year', '')} | Venue: {item.get('venue', '')}")
        st.write(item.get("relevance_summary", ""))
        if item.get("url"):
            st.markdown(f"[Open paper]({item['url']})")

        if st.button(f"Save to reading list #{idx}", key=f"save_{idx}"):
            payload = {
                "topic_id": selected_topic["id"],
                "provider": item["provider"],
                "provider_id": item["provider_id"],
                "title": item["title"],
                "abstract": item.get("abstract", ""),
                "year": item.get("year", ""),
                "authors": item.get("authors", ""),
                "url": item.get("url", ""),
                "venue": item.get("venue", ""),
                "relevance_score": item.get("relevance_score", 0.0),
                "relevance_summary": item.get("relevance_summary", ""),
                "citation_bibtex": item.get("citation_bibtex", ""),
            }
            saved = call_api("POST", "/reading-list/save", payload=payload)
            if saved:
                st.success("Saved")
        st.divider()

with tab_reading:
    st.write("Saved papers and annotations")
    items = call_api("GET", "/reading-list", params={"topic_id": selected_topic["id"]}) or []
    export_format = st.radio("Export format", ["bibtex", "apa"], horizontal=True)
    if st.button("Export citations"):
        exported = call_api(
            "GET",
            "/reading-list/export",
            params={"topic_id": selected_topic["id"], "format": export_format},
        )
        if exported:
            st.download_button(
                label="Download citations",
                data=exported["content"],
                file_name=f"citations_{selected_topic['id']}.{export_format}.txt",
                mime="text/plain",
            )

    for item in items:
        st.markdown(f"### {item['title']}")
        st.write(f"Score: {item['relevance_score']:.4f}")
        st.write(item.get("relevance_summary", ""))
        note = st.text_area("Add annotation", key=f"ann_{item['id']}")
        if st.button("Save note", key=f"save_note_{item['id']}") and note.strip():
            created = call_api(
                "POST",
                f"/reading-list/{item['id']}/annotations",
                payload={"note": note},
            )
            if created:
                st.success("Note saved")
                st.rerun()

        if item.get("annotations"):
            st.write("Annotations:")
            for ann in item["annotations"]:
                st.write(f"- {ann['note']}")
        st.divider()

st.caption("Backend: FastAPI + PostgreSQL/SQLite + Qdrant, Sources: Semantic Scholar, arXiv, Library Catalog")
