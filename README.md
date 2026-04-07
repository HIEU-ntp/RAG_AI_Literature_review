# Starter Code App

A template for building AI Agents in Python.

## Structure

```
├── src/
│   ├── agent.py        # Main agent loop
│   ├── tools.py        # Tool definitions
│   └── config.py       # Configuration
├── scripts/
│   ├── setup_hooks.sh  # One-time hook installer
│   ├── log_hook.py     # AI tool hook handler
│   └── submit_log.py   # Submits logs on git push
├── requirements.txt
├── .env.example
├── AGENTS.md           # Rules for using AI coding agents
├── JOURNAL.md          # Weekly journal — product journey & learnings
└── WORKLOG.md          # Technical decisions, task assignments, brainstorming
```

## Getting Started

### 1. Clone and setup

```bash
git clone <repo-url>
cd <repo>

# Install git pre-push hook (required, run once)
bash scripts/setup_hooks.sh
```

### 2. Configure environment

```bash
cp .env.example .env
```

Open `.env` and fill in your `ANTHROPIC_API_KEY`. The `AI_LOG_*` variables are pre-filled.

### 3. Run

```bash
python -m venv venv
source venv/bin/activate       # Linux/Mac
# or: venv\Scripts\activate    # Windows

pip install -r requirements.txt
python -m src.agent
```

## Research Topic Recommendation Website (RAG)

This repository now also includes a full multi-user web system for research topic recommendation with RAG:

- Semantic search from natural-language problem descriptions
- Retrieval from school library catalog API + Semantic Scholar + arXiv
- Relevance summaries for each candidate paper
- Per-user research topics and search history
- Reading list manager with save, annotations, and citation export

### Stack

- Backend API: FastAPI
- Frontend: React.js (Vite)
- Vector DB: Qdrant
- Relational DB: PostgreSQL (or local SQLite for quick start)
- Embeddings + relevance summaries: OpenAI API

### Environment

Copy `.env.example` to `.env` and update values.

Important variables:

- `OPENAI_API_KEY`
- `DATABASE_URL`
- `QDRANT_URL`
- `SEMANTIC_SCHOLAR_API_KEY` (optional)
- `LIBRARY_CATALOG_API_URL` (optional)

### Run backend

```bash
uvicorn research_rag.api:app --app-dir src --reload --port 8000
```

### Run frontend

In another terminal:

```bash
cd web
npm install
npm run dev
```

Open React app in browser at `http://localhost:5173`, create an account, then create topics and run semantic search.

Optional: set custom API URL for frontend

```bash
cd web
echo "VITE_API_BASE=http://localhost:8000" > .env.local
```

### Deploy on Railway

This repo includes `railway.json` for backend deployment.

Backend start command on Railway:

```bash
uvicorn research_rag.api:app --app-dir src --host 0.0.0.0 --port $PORT
```

Set these Railway variables:

- `OPENAI_API_KEY`
- `DATABASE_URL` (Railway PostgreSQL URL)
- `APP_SECRET`
- `QDRANT_URL` and `QDRANT_API_KEY` (if using Qdrant Cloud)

## Weekly Journal

Update **[JOURNAL.md](./JOURNAL.md)** at the end of every week to document your product-building journey:

- Features shipped
- AI tools used and how they helped
- Hardest problem of the week and how you solved it
- What you'd do differently
- Plan for next week

> JOURNAL.md **must be updated** before each PR. It is your learning record for the course.

## Worklog

Update **[WORKLOG.md](./WORKLOG.md)** whenever your team makes a technical decision or changes direction:

- **Technical decisions** — why did you choose this approach over alternatives?
- **Task assignments** — who does what, by when
- **Brainstorming** — options considered, pros/cons, conclusion
- **Important bugs** — root cause and fix

See each file for the format and examples.

## AI Logging

Prompts and tool calls are **automatically logged** when you use any supported AI tool (Claude Code, Cursor, Codex, Gemini, Copilot). No manual steps needed after running `setup_hooks.sh`.

See [AGENTS.md](./AGENTS.md) for details.
