# Weekly Report 2 — A20-App-121 Project
**Tuần 2 | 07/04/2026**

---

## Bài Toán (Problem Statement)

### Vấn đề của nhóm
Các nhà nghiên cứu phải mất rất nhiều thời gian để tìm kiếm papers liên quan đến chủ đề của họ bằng cách thủ công duyệt các trang như Google Scholar, arXiv, hay Semantic Scholar. Quá trình này:
- **Không có cá nhân hóa**: Một vài papers được khuyến nghị lặp lại, những cái khác bị bỏ lỡ
- **Không có liên kết ngữ cảnh**: Không biết một paper liên quan khác được công bố hay được nghiên cứu bới ai
- **Mất thời gian**: Phải truy cập nhiều nguồn khác nhau, so sánh metadata thủ công

### Giải pháp mà team đưa ra
**AI Research Topic Recommendation System** — một nền tảng RAG tích hợp nhiều nguồn paper, cung cấp:
1. **Tìm kiếm ngữ nghĩa (Semantic Search)**: Sử dụng embeddings để tìm papers tương tự theo ý nghĩa, không chỉ từ khóa
2. **Cá nhân hóa dựa vào hành vi**: Theo dõi những papers nhà nghiên cứu đã lưu, comment, export → học profile của họ → tự động rerank kết quả tìm kiếm
3. **Tích hợp đa nguồn**: Kết hợp Semantic Scholar, arXiv, và cơ sở dữ liệu local để không bỏ sót papers
4. **Quản lý reading list**: Lưu papers, ghi chú annotation, xuất citation theo chuẩn APA/BibTeX
5. **Quản trị đa user**: Hỗ trợ cộng tác, phân quyền admin, quản lý người dùng

---

## Quyết Định Kỹ Thuật (Technical Architecture Decisions)

### [ADR-1] FastAPI Backend + React Frontend — Distributed Architecture
**Bối cảnh**: Team cần một hệ thống có thể scale, dễ maintain, hỗ trợ deployment trên các nền tảng khác nhau.

**Các lựa chọn:**
- Option A: Monolith (Flask/Django + Jinja templates)
- Option B: Microservices (FastAPI + React SPA) ← **CHỌN**
- Option C: Serverless functions (AWS Lambda + API Gateway)

**Quyết định**: Chọn FastAPI + React SPA vì:
- FastAPI nhanh, modern, support async tốt (cần thiết cho RAG pipeline lâu)
- React SPA dễ maintain UI phức tạp, decouple từ backend
- Dễ deploy riêng rẽ (Railway + Vercel)
- Phù hợp với skill set team

**Hệ quả**: 
- Cần setup CORS và env-based URL
- Frontend phải tự quản lý state, auth token
- Dễ test từng phần độc lập

---

### [ADR-2] SQLAlchemy ORM + SQLite (dev) / PostgreSQL (prod)
**Bối cảnh**: Cần database để lưu users, topics, reading list, annotations, user events.

**Các lựa chọn:**
- Option A: Raw SQL queries
- Option B: SQLAlchemy ORM ← **CHỌN**
- Option C: NoSQL (MongoDB)

**Quyết định**: SQLAlchemy ORM vì:
- Type-safe, declarative models
- Dễ migrate schema
- SQLite dev, PostgreSQL prod không phải đổi code

**Hệ quả**:
- Phải normalize schema (users → topics → papers → reading_list → annotations → user_events)
- Cần migration tools cho production

---

### [ADR-3] RAG Pipeline (Retrieval + Ranking + Reranking)
**Bối cảnh**: Tìm kiếm papers phải nhanh mà vẫn đủ relevant, cần cá nhân hóa theo user.

**Các lựa chọn:**
- Option A: Full-text search (SQLite FTS)
- Option B: Deterministic RAG (retrieve → rank → rerank) ← **CHỌN**
- Option C: Full autonomous agent (gọi LLM nhiều lần cho quyết định)

**Quyết định**: Deterministic RAG vì:
- Dự đoán được, dễ debug
- Nhanh (không chờ LLM gọi nhiều lần)
- Vẫn cá nhân hóa: rerank theo user profile

**Pipeline chi tiết**:
```
1. Retrieval: Query Semantic Scholar + arXiv + seed catalog → N candidates
2. Ranking: Sắp xếp score ban đầu theo relevance (BM25 / semantic similarity)
3. Reranking: Nếu user có profile → boost papers match keywords/embeddings của user
4. Summary: Gọi OpenAI để tóm tắt relevant từng paper
```

**Hệ quả**:
- Phải cache embeddings
- Phải offline rebuild user profile every N requests
- Semantic Scholar rate limit → fallback arXiv / seed data

---

### [ADR-4] OpenAI Embeddings + Qdrant Vector DB
**Bối cảnh**: Cần semantic search over papers để tính similarity.

**Các lựa chọn:**
- Option A: Local embeddings (sentence-transformers)
- Option B: OpenAI Embeddings + Qdrant ← **CHỌN**
- Option C: Self-hosted vector DB (Weaviate)

**Quyết định**: OpenAI Embeddings vì:
- Quality tốt, stable API
- Qdrant free cloud tier
- Không phải maintain model locally

**Hệ quả**:
- Phụ thuộc vào OpenAI API cost
- Embeddings cache trong Qdrant

---

### [ADR-5] JWT Stateless Auth + role-based access (is_admin)
**Bối cảnh**: Multi-user system cần auth & authorization.

**Các lựa chọn:**
- Option A: Session-based (Flask session)
- Option B: JWT stateless ← **CHỌN**
- Option C: OAuth2 (Google/GitHub)

**Quyết định**: JWT stateless vì:
- Stateless, dễ scale
- Frontend lưu token ở localStorage
- Support future mobile app
- First registered user → is_admin=True (no need signup panel)

**Hệ quả**:
- Backend không track session
- Token expiry gắn trong JWT payload
- Logout chỉ delete client-side (no revocation list yet)

---

### [ADR-6] Git branching: feature/initial-setup → main
**Bối cảnh**: Code review, deployment pipeline.

**Các lựa chọn:**
- Option A: Direct main commits
- Option B: PR workflow with main ← **CHỌN**
- Option C: Trunk-based development

**Quyết định**: PR workflow + single feature branch vì:
- Team nhỏ nên 1 feature branch đủ
- main = production-ready
- Dễ trigger Railway/Vercel deploy từ main

**Hệ quả**:
- Fast-forward merge (no merge commits)
- Branch naming: feature/initial-setup, feature/personalization, etc.

---

### [ADR-7] Deployment: Railway (backend) + Vercel (frontend)
**Bối cảnh**: Ship lên production với minimal ops overhead.

**Các lựa chọn:**
- Option A: Self-hosted VPS
- Option B: Railway + Vercel (free tier) ← **CHỌN**
- Option C: Docker + Kubernetes

**Quyết định**: Railway + Vercel vì:
- Free tier generous
- Auto-deploy từ GitHub
- Zero-config cho backend (Python + Nixpacks)
- Easy env variables, database provisioning

**Hệ quả**:
- Railway auto-rebuild on push
- Vercel auto-redeploy on push
- Cần set CORS, API_BASE env vars
- Database PostgreSQL managed by Railway

---

## Accomplishments (Tuần 2)

| Task | Status | Notes |
|---|---|---|
| Backend MVP (FastAPI routes) | ✅ | 11 endpoints: auth, topics, search, reading-list, admin, health |
| Semantic search integration | ✅ | Semantic Scholar + arXiv + seed fallback |
| User personalization | ✅ | Event logging + profile rebuilding |
| Admin management | ✅ | List/update/delete users with safeguards |
| React UI (React v18 + Vite) | ✅ | Modern design, green theme, loading spinner |
| Railway backend deployment | ✅ | URL: ai-research-production-0703.up.railway.app |
| Vercel frontend deployment | ⚠️ | Config ready, need env vars + redeploy |
| Local testing | ✅ | Smoke tests passed (health, register, login, /auth/me) |
| Git branching (main + feature) | ✅ | Push to https://github.com/a20-ai-thuc-chien/A20-App-121 |

---

## Challenges & Resolutions

| Issue | Root Cause | Resolution |
|---|---|---|
| SQLite path misaligned | cwd during backend startup was not PROJECT_ROOT | Added path normalization in settings.py |
| arXiv 301 redirect | Old HTTP URLs | Upgraded to HTTPS URLs |
| Semantic Scholar rate limit | Free tier limit 100 req/min | Disable Semantic Scholar when no key; fallback to arXiv + seed |
| Frontend login fail | **API_BASE not set in Vercel build** | Added production fallback to App.jsx |
| Import module error (backend start) | Running uvicorn from wrong dir | Always run from src/ or use PYTHONPATH |

---

## Technical Decisions for Next Week

**Thảo luận với mentor:**

1. **Scaling semantic search**: Hiện tại embed mỗi paper từ abstract → slow. Nên cache embeddings hay batch embed?
2. **User profile decay**: Profile luôn grow? Cần forget old events để model không bias vào quá khứ?
3. **Paper deduplication**: Cùng paper từ 2 sources (arXiv + Semantic Scholar) có cách nào nhận diện?
4. **Collaboration**: Reading list hiện tại per-user. Cần shared reading list giữa users?
5. **Analytics**: Cần track search pattern, save rate → feedback cho product?

---

## Team Reflection

### Khó nhất tuần này
- **Database schema mismatch** khi backend start ở folder sai → users table không có `is_admin` column
- **Learning curve API integrations** (Semantic Scholar, arXiv, Qdrant)
- **Frontend-backend mismatch** khi deploy → CORS, API_BASE URL phải manual setup

### Nếu làm lại, sẽ làm khác
- Setup `.env` validation từ lúc project init → catch config errors sớm
- Mock API responses từ đầu → không bị block rate limit
- Split component UI thành smaller, reusable pieces ngay từ đầu (instead of one big App.jsx)

### What went well
- **Rapid MVP delivery**: Full stack working in 2 weeks
- **Clear separation of concerns**: Backend/frontend deployed independently
- **Early deployment mindset**: Railway + Vercel from day 1, not "deploy later"
- **Documentation**: JOURNAL.md + WORKLOG.md giúp track progress

---

## Kế Hoạch Tuần 3 (Proposed Roadmap)

1. **Testing & QA**: Unit tests cho backend services, E2E tests cho login flow
2. **Performance**: Profile rebuilding optimization, embedding caching
3. **Admin dashboard**: UI để xem analytics (search trends, popular topics)
4. **Collaboration**: Shared reading list + team annotations (if time)
5. **Production readiness**: Error handling, logging, alerting, CI/CD pipeline

---

**Người ghi:** Team A20-App-121  
**Commit hash**: 3f5dcf3 (Fix production API base fallback for login)  
**Trạng thái repo**: feature/initial-setup ready to merge → main
