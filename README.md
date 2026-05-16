# PaperPilot

**Search smarter. Organize topics. Draft better reviews.**

*Better evidence. Better reviews. Better research.*

## Liên kết quan trọng

| | |
|---|---|
| **Live URL** | _(điền sau khi deploy — ví dụ: `https://a20-app-xxx.domain`)_ |
| **Video Demo** | _(điền link video 3–5 phút — YouTube/Drive)_ |
| **Link Slides** | _(điền link video 3–5 phút — YouTube/Drive)_ |

![PaperPilot — Poster](artifacts/poster.png)

---

## Mô tả

**PaperPilot** là workspace khám phá nghiên cứu thông minh: tìm kiếm bài báo đa chế độ, lập kế hoạch truy vấn nhận biết ngữ cảnh paper (paper-aware), quản lý reading list & evidence, và sinh literature review có căn cứ (evidence-grounded).

Thay vì một câu hỏi đơn, PaperPilot “dẫn đường” qua lớp học thuật — từ **query plan** (intent, expansion, ranking) đến **evidence map** và pipeline review có thể truy vết (search history, query traces, review planning).

Mã nguồn triển khai trong repo **`A20-App-121`** (backend `research_rag`, frontend React).

---

## Mục tiêu / Vấn đề giải quyết

| Vấn đề | Cách PaperPilot xử lý |
|--------|------------------------|
| Tìm kiếm một dòng bỏ sót method, dataset, baseline, limitation | **Multi-mode search** + **LLM query planning** (nhiều biến thể, câu hỏi làm rõ, approve trước khi chạy) |
| Khó mở rộng từ một paper đã đọc | **PDF-aware discovery**: upload PDF → PaperProfile → query plan → related work theo problem / method / dataset / limitation |
| Đọc rời rạc, khó gom evidence | **Reading list & evidence cards** — lưu paper, ghi chú, evidence extraction cho review |
| Review thiếu minh bạch, khó kiểm chứng | **Traceable workflow** — search run, variant traces, LLM traces, plan approval |
| Viết literature review chậm, thiếu cấu trúc | **Literature review pipeline** — plan → synthesize → verify → gap detection → expansion → đánh giá |

---

## Tính năng chính

_Năm trụ cột trên poster PaperPilot, ánh xạ sang sản phẩm:_

### 1. Multi-Mode Search

Tìm kiếm linh hoạt theo ngữ cảnh nghiên cứu:

| Chế độ | Mô tả ngắn |
|--------|------------|
| **Simple live** | Retrieval trực tiếp từ Semantic Scholar, arXiv, … — nhanh, không bắt buộc vector DB |
| **LLM-planned** | Sinh **query plan** (intent, variants, clarifying questions) → user approve → multi-query search |
| **Paper-aware** | Upload PDF → trích profile → **tự sinh plan** (PDF-only, không bắt buộc nhập query) |
| **Hybrid** | Kết hợp live APIs và chỉ mục vector **Qdrant** (sau ingestion) |

Điểm nổi bật kỹ thuật: **score breakdown** (embedding, keyword, paper profile, relation, recency), personalization theo topic/user.

### 2. PDF-Aware Discovery

- Upload PDF → trích **PaperProfile** (problem, task, methods, datasets, limitations, key terms, …).
- Chọn **relation focus**: same problem, same method, same dataset, improve limitation, compare baseline, survey background, recent extensions, contrastive.
- Query variants sinh từ paper — **không** ép variant `original` giả khi không có câu hỏi người dùng.
- Hiển thị profile đã trích ngay sau upload.

### 3. Reading List & Evidence Cards

- Quản lý **topic** nghiên cứu và **reading list** theo topic.
- Annotation, keyword cá nhân / loại trừ khi search.
- **Literature Review v2**: evidence extraction theo paper (evidence cards), chunk retrieval, metadata fallback.

### 4. Traceable Workflow

- **Search history**: query, mode, kết quả, latency, warnings.
- **Query variant traces** & **LLM traces** cho từng lần search / review.
- **Query plan** lưu log: variants, clarifying answers, relation types — minh bạch “AI đã search thế nào”.

### 5. Literature Review Pipeline

Quy trình evidence-first, có bước phê duyệt:

```text
Prepare plan → Approve plan → Generate review
     ↓
Gap detection → Expansion search → Refresh plan
     ↓
Evaluation (metrics, optional LLM judge) → Human feedback
```

Outline review theo section (background, methods, datasets, findings, gaps & future work) với verification và citations.

---

## Công nghệ sử dụng

| Lớp | Công nghệ |
|-----|-----------|
| Frontend | React 18, Vite, React Router, Firebase Auth |
| Backend | Python 3.11+, FastAPI, Uvicorn, SQLAlchemy, Pydantic |
| Cơ sở dữ liệu | SQLite (local) / PostgreSQL (Docker, production) |
| Vector DB | Qdrant |
| LLM / Embedding | OpenAI API (`gpt-4o-mini`, `text-embedding-3-small`) |
| Nguồn paper | Semantic Scholar, arXiv, library catalog seed |
| Auth | Firebase Admin + JWT |
| Deploy (tham khảo) | Docker, Google Cloud Run, Firebase Hosting |
| Test | pytest, FastAPI TestClient |

---

## Kiến trúc hệ thống

**User → Frontend (PaperPilot UI) → Backend API → Database + Qdrant + LLM + External scholarly APIs**

![Kiến trúc PaperPilot](artifacts/architecture.png)

```text
User
  → Frontend (React / Vite, Firebase Auth)
  → Backend API (FastAPI — research_rag)
       ├→ Database (users, topics, reading list, search/review runs)
       ├→ Qdrant (hybrid / indexed retrieval)
       ├→ OpenAI (query plan, paper profile, review, embeddings)
       └→ External sources (Semantic Scholar, arXiv, …)
```

---

## Cài đặt

### Yêu cầu

- **Python** 3.11+
- **Node.js** 18+ và **npm**
- **OpenAI API key** (query planning, PDF-aware, literature review)
- **Firebase project** (đăng nhập web)
- _(Tùy chọn)_ **Docker** — Qdrant + PostgreSQL + API

### 1. Clone và môi trường Python

```powershell
cd d:\VinUni\Project\A20-App-121

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Cấu hình backend

```powershell
copy .env.example .env
```

Tối thiểu trong `.env`:

```env
OPENAI_API_KEY=sk-...
APP_SECRET=your-secret-at-least-32-characters
DATABASE_URL=sqlite:///./research_rag.db
QDRANT_URL=http://localhost:6333
```

### 3. Cấu hình frontend

```powershell
copy web\.env.local.example web\.env.local
```

Trong `web/.env.local`:

```env
VITE_API_BASE=http://localhost:8080
VITE_FIREBASE_API_KEY=...
VITE_FIREBASE_AUTH_DOMAIN=...
VITE_FIREBASE_PROJECT_ID=...
```

### 4. _(Tùy chọn)_ Docker

```powershell
docker compose up -d
```

---

## Chạy dự án

**Terminal 1 — API (port 8080):**

```powershell
cd d:\VinUni\Project\A20-App-121
.\.venv\Scripts\Activate.ps1
python run_server.py
```

**Terminal 2 — Web (port 5173):**

```powershell
cd d:\VinUni\Project\A20-App-121\web
npm install
npm run dev
```

**Kiểm tra:**

```powershell
curl http://localhost:8080/health
```

| Dịch vụ | URL |
|---------|-----|
| PaperPilot (web) | http://localhost:5173 |
| API | http://localhost:8080 |
| Swagger | http://localhost:8080/docs |

> Đặt `VITE_API_BASE=http://localhost:8080` trong `web/.env.local` (tránh mặc định port 8000).

**Tests:**

```powershell
$env:PYTHONPATH = "src"
pytest tests/ -q
```

---

## Hướng dẫn sử dụng

### Đăng nhập

Mở web app → đăng nhập **Firebase**.

### Luồng tìm kiếm (Multi-Mode)

1. Tạo **topic** (tiêu đề + mô tả).
2. Chọn chế độ search phù hợp.
3. Với **LLM-planned / hybrid / paper-aware**: **Preview Plan** → trả lời clarifying questions → **Approve** → **Search**.
4. Xem kết quả, **score breakdown**, lưu vào reading list.

### Luồng PDF-Aware (điểm nhấn PaperPilot)

1. Chọn **Paper-aware**.
2. **Upload PDF** → profile + query plan tự sinh (không cần nhập query).
3. Chỉnh **relation focus**; nếu plan **stale**, bấm **Preview Plan** để tạo lại.
4. Chọn variants → **Approve** → **Search**.

### Luồng Literature Review

1. Bổ sung paper vào reading list.
2. **Prepare plan** → chỉnh section / evidence → **Approve** → **Generate**.
3. (Tuỳ chọn) **Detect gaps** → expansion → refresh plan → **Evaluate** / feedback.

### API

- Tài liệu tương tác: `http://localhost:8080/docs`
- Ví dụ: `POST /search`, `POST /query-plan`, `POST /paper-context/upload`, `POST /literature-review-v2`

---

## Cấu trúc repo

```text
A20-App-121/                 # Mã nguồn PaperPilot
├── artifacts/
│   ├── poster.png           # Branding & overview
│   └── architecture.png
├── src/research_rag/        # Backend
├── web/                     # Frontend PaperPilot UI
├── tests/
├── docker-compose.yml
└── run_server.py
```

---

## Tài liệu kỹ thuật

- `paper_aware_pdf_only_implementation_guide.md`
- `paper_aware_pdf_only_remaining_fixes.md`
- `paper_aware_pdf_only_final_remaining_fixes.md`

---

## Đội ngũ & license

Dự án **PaperPilot** — nhóm môn học **A20-App-121**. _(Cập nhật danh sách thành viên và license khi nộp bài.)_
