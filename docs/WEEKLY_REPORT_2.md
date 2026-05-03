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

### FastAPI Backend + React Frontend — Distributed Architecture
**Bối cảnh**: Team cần một hệ thống có thể scale, dễ maintain, hỗ trợ deployment trên các nền tảng khác nhau.

- Microservices (FastAPI + React SPA) ← **CHỌN**

**Quyết định**: Chọn FastAPI + React SPA vì:
- FastAPI nhanh, modern, support async tốt (cần thiết cho RAG pipeline lâu)
- React SPA dễ maintain UI phức tạp, decouple từ backend
- Dễ deploy riêng rẽ (Railway + Vercel)
- Phù hợp với skill set team

---

### SQLAlchemy ORM + SQLite (dev) / PostgreSQL (prod)
**Bối cảnh**: Cần database để lưu users, topics, reading list, annotations, user events.

- SQLAlchemy ORM ← **CHỌN**

**Quyết định**: SQLAlchemy ORM vì:
- Type-safe, declarative models
- Dễ migrate schema
- SQLite dev, PostgreSQL prod không phải đổi code


---

### RAG Pipeline (Retrieval + Ranking + Reranking)
**Bối cảnh**: Tìm kiếm papers phải nhanh mà vẫn đủ relevant, cần cá nhân hóa theo user.

- Deterministic RAG (retrieve → rank → rerank) ← **CHỌN**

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
---

### OpenAI Embeddings + Qdrant Vector DB
**Bối cảnh**: Cần semantic search over papers để tính similarity.

- OpenAI Embeddings + Qdrant ← **CHỌN**

**Quyết định**: OpenAI Embeddings vì:
- Quality tốt, stable API
- Qdrant free cloud tier
- Không phải maintain model locally

---

### JWT Stateless Auth + role-based access (is_admin)
**Bối cảnh**: Multi-user system cần auth & authorization.

- JWT stateless ← **CHỌN**

**Quyết định**: JWT stateless vì:
- Stateless, dễ scale
- Frontend lưu token ở localStorage
- Support future mobile app
- First registered user → is_admin=True (no need signup panel)


---

### Git branching: feature/initial-setup → main
**Bối cảnh**: Code review, deployment pipeline.

- PR workflow with main ← **CHỌN**


**Quyết định**: PR workflow + single feature branch vì:
- Team nhỏ nên 1 feature branch đủ
- main = production-ready
- Dễ trigger Railway/Vercel deploy từ main


---

### Deployment: Railway (backend) + Vercel (frontend)
**Bối cảnh**: Ship lên production với minimal ops overhead.

- Option B: Railway + Vercel (free tier) ← **CHỌN**

**Quyết định**: Railway + Vercel vì:
- Free tier generous
- Auto-deploy từ GitHub
- Zero-config cho backend (Python + Nixpacks)
- Easy env variables, database provisioning

---

**Người ghi:** Do Minh Hieu 

