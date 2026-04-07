# Instruct.md

## Muc tieu
Tai lieu nay ghi lai toan bo nhung gi da duoc thuc hien theo dung trinh tu de xay dung he thong goi y de tai nghien cuu su dung RAG tren codebase A20-App-121.

## Giai doan 1: Kiem tra code ban dau va chay thu
1. Doc AGENTS.md de nam quy tac lam viec trong repo.
2. Kiem tra cau truc repo, README.md, requirements.txt, src/agent.py, src/tools.py, src/config.py.
3. Xac nhan repo chua co bo test tu dong (khong co tests/ hay test_*.py).
4. Chay syntax check va smoke test local.
5. Phat hien loi syntax do ky tu " thua o cuoi file trong src/tools.py va src/config.py.
6. Xoa ky tu loi, chay lai py_compile va smoke test.
7. Xac nhan app agent co the start/stop bang lenh printf 'quit\n' | python -m src.agent.

## Giai doan 2: Kiem tra duong model OpenAI
1. Chay test goi model thuc te qua src.agent:
   - Tao client
   - Goi run_agent_loop voi prompt ngan
2. Nhan ket qua HTTP 200 va response "OK" => duong ket noi model hoat dong.

## Giai doan 3: Scaffolding he thong RAG web da nguoi dung
Da tao module moi: src/research_rag

### 3.1 Cau truc file da tao
- src/research_rag/__init__.py
- src/research_rag/settings.py
- src/research_rag/db.py
- src/research_rag/models.py
- src/research_rag/schemas.py
- src/research_rag/auth.py
- src/research_rag/deps.py
- src/research_rag/api.py
- src/research_rag/clients/__init__.py
- src/research_rag/clients/sources.py
- src/research_rag/clients/openai_client.py
- src/research_rag/clients/qdrant_client.py
- src/research_rag/services/__init__.py
- src/research_rag/services/retrieval.py
- src/research_rag/services/citations.py
- src/research_rag/ui/streamlit_app.py

### 3.2 Chuc nang backend FastAPI da xay dung
1. Auth:
   - POST /auth/register
   - POST /auth/login
2. Topic theo user:
   - POST /topics
   - GET /topics
3. Semantic search RAG:
   - POST /search
4. Reading list manager:
   - POST /reading-list/save
   - GET /reading-list
   - POST /reading-list/{item_id}/annotations
   - GET /reading-list/export?format=bibtex|apa
5. Health check:
   - GET /health

### 3.3 Chuc nang RAG da trien khai
1. Data sources (co the enable/disable per source):
   - **arXiv API** (ENABLE_ARXIV=true): Active, hoat dong on dinh sau HTTPS fix
   - **Semantic Scholar API** (ENABLE_SEMANTIC_SCHOLAR=false): Disabled, can API key de activate
   - **Library catalog API** (ENABLE_LIBRARY_CATALOG=false): Optional, neu co endpoint tu truong
   - **Local seed fallback** (USE_LOCAL_SEED_CATALOG=false): Demo data khi cac API khong dung
2. Embedding + summarize:
   - OpenAI embedding model (text-embedding-3-small)
   - OpenAI chat model (gpt-4o-mini) de tom tat relevance
3. Vector search:
   - Qdrant collection "papers"
4. Fallback:
   - Neu Qdrant hoac source ngoai loi, he thong fallback lexical ranking de khong bi vo luong search.

### 3.4 Database schema da trien khai
- users
- research_topics
- search_logs
- papers
- reading_list_items
- annotations

Tat ca endpoint deu rang buoc user_id de dam bao du lieu tung tai khoan tach rieng.

## Giai doan 4: Frontend Streamlit
Da tao giao dien streamlit_app.py gom:
1. Register/Login
2. Tao topic
3. Search bang mo ta ngon ngu tu nhien
4. Hien top papers + relevance summary
5. Save vao reading list
6. Add annotation
7. Export citations (bibtex/apa)

## Giai doan 5: Cap nhat config va tai lieu
1. Cap nhat requirements.txt them:
   - fastapi, uvicorn, sqlalchemy, pydantic-settings, PyJWT, email-validator,
     qdrant-client, streamlit, requests
2. Cap nhat .env.example:
   - APP_SECRET, JWT_EXP_MINUTES
   - OPENAI_CHAT_MODEL, OPENAI_EMBEDDING_MODEL
   - DATABASE_URL
   - QDRANT_URL, QDRANT_API_KEY, QDRANT_COLLECTION
   - SEMANTIC_SCHOLAR_API_KEY, SEMANTIC_SCHOLAR_URL, ARXIV_URL, LIBRARY_CATALOG_API_URL
3. Cap nhat README.md:
   - Huong dan chay backend/frontend
   - Huong dan deploy Railway
4. Tao railway.json cho lenh start backend tren Railway.

## Giai doan 6: Seed du lieu fallback catalog
1. Tao folder data/
2. Tao data/library_catalog_seed.json
3. Cai fallback trong clients/sources.py:
   - Neu LIBRARY_CATALOG_API_URL rong, doc seed local va rank theo token overlap.

Muc tieu: dam bao search van co ket qua trong local/manual test.

## Giai doan 7: Test va xac nhan he thong
### 7.1 Kiem tra syntax
Da chay:
- python -m py_compile src/research_rag/*.py src/research_rag/clients/*.py src/research_rag/services/*.py src/research_rag/ui/*.py
Ket qua: pass.

### 7.2 Smoke test API bang TestClient
Da test end-to-end:
1. Register/Login
2. Create topic
3. Search
4. Save reading item
5. Annotate
6. Export
Ket qua: pass, tra ve search_results > 0 voi seed fallback.

### 7.3 Chay service that
1. Chay backend uvicorn
2. Goi /health nhan {"status":"ok"}
3. Chay streamlit
4. Xac nhan URL local hoat dong

## Giai doan 8: Fix loi StreamlitSecretNotFoundError
Van de:
- Streamlit bi crash neu khong co secrets.toml

Cach xu ly da ap dung:
1. Sua src/research_rag/ui/streamlit_app.py
2. Them ham resolve_api_base():
   - Uu tien bien moi truong API_BASE
   - Neu khong co, thu doc st.secrets API_BASE
   - Neu van khong co, fallback http://localhost:8000
3. Chay lai py_compile cho file UI
4. Xac nhan app khong con phu thuoc bat buoc vao secrets.toml.

## Giai doan 9: Fix .env path resolution va SOURCE toggles
### 9.1 Fix .env path resolution
Van de:
- settings.py su dung env_file=".env" (duong dan tuong doi), khien load sai file neu chay tu folder khac

Cach xu ly:
1. Thay doi env_file=".env" thanh env_file=PROJECT_ROOT / ".env"
2. Dung pathlib.Path de xac dinh duong dan tuyet doi tu file hien tai
3. Ket qua: settings luon load dung .env o root du an

### 9.2 Fix arXiv API URL (HTTP -> HTTPS)
Van de:
- arXiv API ban dau dung http://export.arxiv.org/api/query
- Server arXiv tra 301 redirect (Moved Permanently) sang HTTPS
- httpx client khong tu dong theo redirect, chi tra error

Cach xu ly:
1. Thay doi settings.py: arxiv_url = "https://export.arxiv.org/api/query"
2. Cap nhat .env: ARXIV_URL=https://export.arxiv.org/api/query
3. Cap nhat .env.example: ARXIV_URL=https://export.arxiv.org/api/query
4. Ket qua: arXiv API hoat dong dung (khong con 301 error)

### 9.3 Disable Semantic Scholar (429 rate limit)
Van de:
- Semantic Scholar API cap 429 (too many requests) khi dung free tier khong co API key

Giai phap tam thoi:
1. .env: ENABLE_SEMANTIC_SCHOLAR=false
2. Backend tu dong skip Semantic Scholar, ti khon search chi dung arXiv
3. Khi user co SEMANTIC_SCHOLAR_API_KEY:
   - Cap nhat .env: SEMANTIC_SCHOLAR_API_KEY=<key>
   - Set ENABLE_SEMANTIC_SCHOLAR=true
   - Restart backend

## Giai doan 10: Luu y van hanh
1. Neu run uvicorn tu ngoai root project, can dung app-dir tuyet doi de tranh ModuleNotFoundError.
2. Lenh backend on dinh:
   - /Users/dominhhieu/code/.venv/bin/python -m uvicorn research_rag.api:app --app-dir /Users/dominhhieu/code/A20-App-121/src --host 0.0.0.0 --port 8000
3. Lenh frontend:
   - /Users/dominhhieu/code/.venv/bin/python -m streamlit run /Users/dominhhieu/code/A20-App-121/src/research_rag/ui/streamlit_app.py --server.port 8501
4. Kill process cu neu can:
   - pkill -f "uvicorn.*8000" || true
   - pkill -f "streamlit.*8501" || true

## Giai doan 11: Ca nhan hoa tim kiem tu hanh vi nguoi dung
Muc tieu:
- De AI hoc tu khoa va paper nguoi dung da luu de toi uu xep hang cho cac lan tim kiem sau.

### 11.1 Thay doi du lieu (database)
Da them 2 bang moi:
1. user_events
   - Luu cac su kien hanh vi: search, save, annotation, export
   - Truong chinh: user_id, topic_id, provider, provider_id, event_type, weight, query, created_at
2. user_profiles
   - Luu ho so so thich theo user
   - Truong chinh: keyword_profile_json, embedding_profile_json, updated_at

### 11.2 Thiet ke hoc tu hanh vi
Da tao file moi: src/research_rag/services/personalization.py

Thanh phan chinh:
1. log_user_event(...)
   - Ghi nhan su kien theo trong so:
     - search = 1.0
     - save = 3.0
     - annotation = 4.0
     - export = 2.0
2. rebuild_user_profile(...)
   - Tong hop query lich su + papers da luu
   - Tao keyword profile (top keyword co trong so)
   - Tao embedding profile bang weighted average embedding paper
3. personalize_ranked_results(...)
   - Re-rank ket qua retrieval theo cong thuc hybrid:
     final_score = 0.65 * base_score + 0.20 * embedding_similarity + 0.15 * keyword_score

### 11.3 Tich hop vao API hien tai
Da sua src/research_rag/api.py:
1. /search
   - Ghi event "search"
   - Rebuild profile
   - Load profile va dua vao rag_search(...) de re-rank ca nhan hoa
2. /reading-list/save
   - Ghi event "save"
   - Rebuild profile sau khi save
3. /reading-list/{item_id}/annotations
   - Ghi event "annotation"
   - Rebuild profile sau khi note
4. /reading-list/export
   - Ghi event "export"

### 11.4 Tich hop vao retrieval pipeline
Da sua src/research_rag/services/retrieval.py:
1. Mo rong ham rag_search(...) nhan user_profile (optional)
2. Neu co profile thi goi personalize_ranked_results(...) truoc buoc summarize

### 11.5 Ly do chon thiet ke nay
1. On dinh:
   - Van giu retrieval pipeline hien tai lam xương song, khong doi sang full autonomous agent.
2. Ca nhan hoa theo user:
   - Moi user co profile rieng, khong tron du lieu giua tai khoan.
3. Mo rong duoc:
   - Sau nay co the thay scoring heuristic bang learning-to-rank model ma khong can doi API contract.
4. Co fallback:
   - Neu embedding loi, he thong van co base ranking + keyword signal.

## Tong ket
He thong da duoc xay dung va kiem tra theo trinh tu:
1. Fix code base cu de chay on dinh
2. Them backend RAG da nguoi dung
3. Them frontend web
4. Them fallback du lieu de test local
5. Them deploy config Railway
6. Chay test syntax + API + service that
7. Fix loi streamlit secrets
8. Fix .env path resolution (luon load tu root du an)
9. Fix arXiv URL (HTTP -> HTTPS) de tranh 301 redirect error
10. Cap nhat Semantic Scholar API key va bat lai source tim kiem
11. Them ca nhan hoa tim kiem dua tren hanh vi user (events + profile + rerank)

Trang thai hien tai:
- Co the chay local end-to-end
- Co login theo user
- Co semantic search hybrid (ENABLE_ARXIV=true, ENABLE_SEMANTIC_SCHOLAR=true)
- Co co che hoc so thich user de toi uu ket qua tim kiem lan sau
- Co reading list, annotation, export citation
- San sang de nang cap tiep voi migration Alembic, monitoring, va production hardening.

Ghi chu: Hien tai search dang dung hybrid Semantic Scholar + arXiv.

## Phu luc A: Cach chay he thong

### A.1 Chuan bi
1. Vao thu muc du an:
   - cd /Users/dominhhieu/code/A20-App-121
2. Tao file .env neu chua co:
   - cp .env.example .env
3. Cap nhat .env voi cac toggle nguon du lieu:
   - ENABLE_ARXIV=true (active, hoat dong)
   - ENABLE_SEMANTIC_SCHOLAR=true (active khi da co API key)
   - ENABLE_LIBRARY_CATALOG=false (optional)
   - USE_LOCAL_SEED_CATALOG=false (optional demo fallback)
4. Cai dependency:
   - /Users/dominhhieu/code/.venv/bin/pip install -r requirements.txt

### A.2 Chay backend
1. Chay lenh:
   - /Users/dominhhieu/code/.venv/bin/python -m uvicorn research_rag.api:app --app-dir /Users/dominhhieu/code/A20-App-121/src --host 0.0.0.0 --port 8000
2. Kiem tra backend:
   - curl -sS http://127.0.0.1:8000/health
3. Ket qua mong doi:
   - {"status":"ok"}

### A.3 Chay frontend Streamlit
1. terminal moi va chay:
   - /Users/dominhhieu/code/.venv/bin/python -m streamlit run /Users/dominhhieu/code/A20-App-121/src/research_rag/ui/streamlit_app.py --server.port 8501
2. Truy cap:
   - http://localhost:8501

### A.4 Neu can cau hinh API_BASE thu cong
1. Dat bien moi truong truoc khi chay Streamlit:
   - export API_BASE=http://localhost:8000

## Phu luc B: Cach test

### B.1 Test nhanh syntax
1. Chay:
   - /Users/dominhhieu/code/.venv/bin/python -m py_compile src/research_rag/*.py src/research_rag/clients/*.py src/research_rag/services/*.py src/research_rag/ui/*.py
2. Ket qua mong doi:
   - Khong co output la pass.

### B.2 Test API tu dong (end-to-end)
1. Chay script TestClient:
   - /Users/dominhhieu/code/.venv/bin/python - <<'PY'
from fastapi.testclient import TestClient
from src.research_rag.api import app

client = TestClient(app)
email = "test_user@example.com"
password = "Password123"

r = client.post("/auth/register", json={"email": email, "full_name": "Test User", "password": password})
if r.status_code == 409:
    r = client.post("/auth/login", json={"email": email, "password": password})
assert r.status_code == 200, r.text

token = r.json()["access_token"]
headers = {"Authorization": f"Bearer {token}"}

r = client.post("/topics", json={"title":"Test Topic","description":"semantic search for education recommendation"}, headers=headers)
assert r.status_code == 200, r.text
topic_id = r.json()["id"]

r = client.post("/search", json={"topic_id": topic_id, "query":"semantic search recommendation education", "top_k":5}, headers=headers)
assert r.status_code == 200, r.text
results = r.json()["results"]
print("search_results:", len(results))

if results:
    x = dict(results[0]); x["topic_id"] = topic_id
    r = client.post("/reading-list/save", json=x, headers=headers)
    assert r.status_code == 200, r.text
    item_id = r.json()["id"]
    r = client.post(f"/reading-list/{item_id}/annotations", json={"note":"test note"}, headers=headers)
    assert r.status_code == 200, r.text

r = client.get("/reading-list/export", params={"topic_id":topic_id, "format":"bibtex"}, headers=headers)
assert r.status_code == 200, r.text
print("ALL_TESTS_PASSED")
PY
2. Ket qua mong doi:
   - In ra ALL_TESTS_PASSED.

### B.3 Test manual tren web
Checklist:
1. Register hoac Login thanh cong
2. Tao 1 topic moi
3. Nhap cau query tu nhien va bam Run search
4. Xac nhan danh sach paper hien ra
5. Save 1 paper vao reading list
6. Them annotation
7. Export citation bibtex hoac apa thanh cong

### B.4 Loi thuong gap va cach xu ly nhanh
1. Loi ModuleNotFoundError khi chay uvicorn:
   - Dung --app-dir tuyet doi nhu lenh o A.2
2. Loi StreamlitSecretNotFoundError:
   - Da duoc fix trong code, hoac dat API_BASE qua env
3. Search ra 0 ket qua:
   - Kiem tra mang/API ngoai; he thong co fallback local catalog seed de test.
