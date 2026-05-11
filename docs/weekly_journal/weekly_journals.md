# Weekly Journal

Ghi lại hành trình xây dựng sản phẩm mỗi tuần — những gì đã làm, học được gì, AI giúp như thế nào.

> **Cập nhật mỗi cuối tuần** (trước khi tạo PR). Không cần dài, chỉ cần thật.

---

## Tuần 3 — 14/04/2026

### Đã làm
- Thiết lập FastAPI backend với cấu trúc module: api, models, services, clients.
- Cấu hình PostgreSQL database trên Cloud SQL với SQLAlchemy ORM.
- Tích hợp Firebase Authentication cho đăng ký/đăng nhập bằng Firebase Admin SDK.
- Xây dựng REST API endpoints: /auth/register, /auth/login, /auth/me.
- Thiết kế database schema: User, ResearchTopic, Paper, ReadingListItem, Annotation, SearchLog, UserProfile.
- Setup Docker container cho backend với multi-stage build.
- Cấu hình uvicorn và health check endpoint.

### Khó nhất tuần này
- Firebase token verification yêu cầu cấu hình credentials phức tạp, phải tạo service account và lưu secret.
- SQLAlchemy với Cloud SQL Python Connector cần import đúng path và handle connection pool.
- Migration từ SQLite local sang PostgreSQL Cloud SQL cần đảm bảo schema tương thích.

### AI tool đã dùng
| Tool | Dùng để làm gì | Kết quả |
|---|---|---|
| Claude Code | Thiết kế kiến trúc FastAPI project, hướng dẫn SQLAlchemy với Cloud SQL | Giảm thời gian setup database connection |
| GitHub Copilot | Autocomplete models và API endpoints | Rút ngắn thời gian viết code |

### Học được
- FastAPI với Dependency Injection giúp code clean và dễ test hơn.
- Cloud SQL Python Connector cần chạy trong môi trường có network access đến GCP.
- Nên tách biệt secrets vào environment variables thay vì hard-code.

### Nếu làm lại, sẽ làm khác
- Tạo migration script ngay từ đầu thay vì để Base.metadata.create_all tự tạo.
- Viết unit tests cho auth middleware trước khi tích hợp Firebase.

### Kế hoạch tuần tới
- Hoàn thiện Topic CRUD endpoints và reading list management.
- Tích hợp Semantic Scholar API cho search functionality.
- Bắt đầu xây dựng frontend React/Vite.

---

## Tuần 4 — 21/04/2026

### Đã làm
- Xây dựng Topic management API: create, list, update, delete với user ownership.
- Tích hợp Semantic Scholar API và arXiv API cho tìm kiếm paper.
- Thiết lập Reading List: save paper, add annotations, export citations (BibTeX, APA).
- Thiết kế UserProfile service để lưu trữ keyword preferences và embedding vectors.
- Xây dựng personalized search ranking dựa trên user behavior (save, annotate patterns).
- Thiết kế cơ chế fallback khi external APIs fail: dùng seed data từ local catalog.
- Tạo trang quản trị (admin) để quản lý users: list, update, delete, activate/deactivate.

### Khó nhất tuần này
- Semantic Scholar free tier có rate limit, cần implement retry logic và cache.
- arXiv API trả về XML cần parse, một số paper không có abstract.
- Personalized ranking cần balance giữa relevance và personalization signals.

### AI tool đã dùng
| Tool | Dùng để làm gì | Kết quả |
|---|---|---|
| Claude Code | Thiết kế personalized ranking algorithm, debug XML parsing | Phát hiện edge cases trong data |
| GitHub Copilot | Viết parser cho arXiv API response | Tiết kiệm thời gian coding |

### Học được
- Semantic Scholar Graph API pagination và field selection quan trọng để tối ưu quota.
- User behavior signals (save, annotate) có thể dùng hiệu quả mà không cần full ML model.
- Fallback strategy quan trọng khi dùng external APIs không ổn định.

### Nếu làm lại, sẽ làm khác
- Thêm caching layer sớm hơn cho API responses.
- Viết interface cho search providers để dễ thay đổi implementation.

### Kế hoạch tuần tới
- Hoàn thiện frontend với React/Vite.
- Thêm scoring system cho search results.
- Chuẩn bị deploy lên Cloud Run.

---

## Tuần 5 — 28/04/2026

### Đã làm
- Xây dựng scoring system cho search results: 40% base + 15% embedding + 10% keyword + 35% AI keyword.
- Tích hợp OpenAI API để extract keywords từ search query bằng text-embedding-3-small.
- Tạo Literature Review generation endpoint: tổng hợp saved papers thành review tự động.
- Thiết kế UI với React + Vite: Home, Topic, Research, Review tabs.
- Tích hợp Firebase Auth vào frontend với Firebase SDK.
- Deploy backend lên Cloud Run, frontend lên Firebase Hosting.

### Khó nhất tuần này
- Scoring formula cần cân bằng để không bias quá mạnh về bất kỳ component nào.
- AI keyword extraction có cost, cần cache hoặc fallback khi API fail.
- Literature review generation cần format output đẹp và có structure.

### AI tool đã dùng
| Tool | Dùng để làm gì | Kết quả |
|---|---|---|
| Claude Code | Thiết kế scoring algorithm, prompt cho literature review | Review output có structure tốt |
| OpenAI API | Extract keywords, generate embeddings | Tăng accuracy của search |

### Học được
- Embedding similarity là signal mạnh cho semantic search.
- Literature review generation có thể automation phần lớn nhưng cần human review.
- Cloud Run và Firebase Hosting deploy nhanh và không tốn phí cho tier nhỏ.

### Nếu làm lại, sẽ làm khác
- Thêm A/B testing cho scoring weights.
- Cache embeddings cho papers để tránh recalculate.

### Kế hoạch tuần tới
- Thêm score breakdown modal hiển thị chi tiết từng component.
- Fix UI bugs và improve UX.
- Thêm annotation keywords để boost search.

---

## Tuần 6 — 05/05/2026

### Đã làm
- Thêm score breakdown modal hiển thị chi tiết từng thành phần điểm.
- Fix annotation keywords extraction từ user annotations trong saved papers.
- Tích hợp AI keywords vào search với 35% weight.
- Update UI: dark green theme, keyword tags styling, login/register forms.
- Deploy lại Cloud Run sau mỗi code change.
- Setup CI/CD với GitHub Actions và Cloud Build.

### Khó nhất tuần này
- Cloud Run deployment fail liên tục do Docker build issues và ARM architecture.
- GitHub Actions self-hosted runners không hoạt động, phải dùng manual deploy.
- Docker multi-stage build mất 10+ phút mỗi lần build.

### AI tool đã dùng
| Tool | Dùng để làm gì | Kết quả |
|---|---|---|
| Claude Code | Debug Cloud Run deployment, tối ưu Dockerfile | Build thành công sau nhiều lần thử |

### Học được
- Cloud Build GCP có thể build cross-platform (AMD64) tốt hơn local Docker.
- Cloud Run cần đặt environment variables đúng để connect Cloud SQL.
- Manual deploy là backup khi CI/CD không hoạt động.

### Nếu làm lại, sẽ làm khác
- Setup Cloud Build ngay từ đầu thay vì local Docker.
- Viết checklist deployment để tránh quên environment variables.

### Kế hoạch tuần tới
- Fix text overflow trong topic cards.
- Thêm toast notifications cho user feedback.
- Truncate topic summary trong review tab.

---

## Tuần 7 — 12/05/2026

### Đã làm
- Thêm toast notifications: hiển thị ở góc phải, tự động mất sau 3 giây.
- Thêm truncate cho topic summary trong review tab: 3 dòng + "read more".
- Fix text overflow trong topic cards khi title/description quá dài.
- Fix topic selection trong review tab: vẫn ở tab review thay vì nhảy sang research.
- Phát hiện và fix database connection: Cloud Run không có DB credentials, app dùng SQLite fallback.
- Add Cloud SQL credentials vào Cloud Run environment variables.
- Fix delete topic với cascade delete cho user_events.
- Fix user-profile endpoint với error handling.

### Khó nhất tuần này
- Topics bị mất sau refresh - nguyên nhân là database dùng SQLite thay vì Cloud SQL.
- Cloud Run không có database credentials trong environment variables.
- user_profiles table thiếu topic_id column, gây lỗi khi delete topic.

### AI tool đã dùng
| Tool | Dùng để làm gì | Kết quả |
|---|---|---|
| Claude Code | Debug database connection, trace logs trong Cloud Run | Tìm ra root cause và fix |

### Học được
- Cloud Run service cần được set environment variables explicitly khi deploy.
- Database connection issues có thể debug bằng checking logs trong Cloud Logging.
- Nên validate schema database trước khi query để tránh runtime errors.

### Nếu làm lại, sẽ làm khác
- Kiểm tra Cloud Run environment variables ngay sau first deployment.
- Setup monitoring/alerting cho database connection failures.

### Kế hoạch tuần tới
- Clean up duplicate users và old topics.
- Thêm backup strategy cho database.
- Improve overall UI/UX dựa trên user feedback.