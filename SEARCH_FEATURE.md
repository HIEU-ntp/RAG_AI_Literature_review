# Tài liệu: Tính năng Search (A20-App-121)

Tài liệu mô tả **phần search** trong dự án: thành phần có gì, luồng xử lý chi tiết, và cách dùng (API + giao diện web).

---

## 1. Tổng quan

Search giúp người dùng tìm bài báo liên quan đến **một topic** đã tạo, dựa trên câu hỏi/từ khóa nghiên cứu. Hệ thống:

- Gọi nguồn **live** (Semantic Scholar, arXiv) và/hoặc chỉ mục **Qdrant** (tùy chế độ).
- Có thể **cá nhân hóa** theo profile keyword/embedding của user trên topic đó.
- Hỗ trợ **lập kế hoạch truy vấn bằng LLM** (query plan): nhiều biến thể câu query, câu hỏi làm rõ (clarifying), và (tuỳ chế) **bối cảnh bài PDF** để tìm bài tương tự hoặc liên quan theo quan hệ.

Các endpoint chính:

| Endpoint | Mục đích |
|----------|-----------|
| `POST /search` | Thực hiện tìm kiếm, trả về danh sách `PaperResult` |
| `POST /query-plan` | Xem trước **QueryPlan** (không chạy full search) |
| `POST /extract-keywords` | Tách keyword từ câu query (web thường gọi trước search) |
| `POST /paper-context/upload` | Upload PDF để dùng `paper_aware` / `hybrid` |

---

## 2. Các chế độ search (`search_mode`)

Giá trị hợp lệ (schema `SearchMode`):

| Giá trị | Ý nghĩa ngắn gọn |
|---------|------------------|
| `simple_live` | Một query, live API, không dùng query plan (trừ khi bật `use_query_planning`) |
| `llm_text` | Query plan từ LLM (hoặc `query_plan_override`), chỉ nhánh **live** đa query |
| `paper_aware` | Giống đa query nhưng có **paper profile** từ PDF + `relation_types` |
| `hybrid` | Kết hợp kết quả **live** (đa query + seed từ paper) và **indexed** (Qdrant, tối đa 4 variant đầu) |

**Legacy:** giá trị `live` được coerce thành `simple_live`.

### 2.1 `simple_live` (không `use_query_planning`)

- Gọi `live_rag_search`: Semantic Scholar + arXiv, chunk abstract/title, embedding, xếp hạng.
- Nếu có **`excluded_keywords`**: server lấy thêm ứng viên (`top_k * 3`, tối đa 50), lọc bỏ bài có từ khóa cấm trong title/abstract, rồi cắt còn `top_k`.

### 2.2 `simple_live` + `use_query_planning: true`

- Xử lý như **`llm_text`** (effective mode trả về `llm_text`).

### 2.3 `llm_text`

1. Lấy **QueryPlan** qua `_query_plan_from_payload_or_llm` (xem mục 4).
2. Ghi **QueryPlanLog** vào DB.
3. Gọi `planned_multi_query_search` với `paper_profile=None`, `search_mode="llm_text"`.

### 2.4 `paper_aware`

- Bắt buộc **`paper_context_id`** (400 nếu thiếu).
- Load/extract **PaperProfile** từ PDF đã upload.
- Query plan + `planned_multi_query_search` với `paper_profile` và `relation_types`.

### 2.5 `hybrid`

- Nếu có `paper_context_id`: load profile như `paper_aware`.
- Query plan với `search_mode="hybrid"`.
- **`hybrid_planned_search`**:
  - Chạy `planned_multi_query_search` với `search_mode="hybrid"` (pool lớn hơn `top_k`).
  - Thêm leg **indexed**: với tối đa 4 variant đầu của plan, gọi `rag_search` (Qdrant).
  - Gộp theo `paper_dedupe_key`, loại bài vi phạm `excluded_keywords`.
  - Tính điểm lại (batch embedding ứng viên nếu có paper profile), sort, trả về `top_k`.

---

## 3. Luồng đa query có kế hoạch (`planned_multi_query_search`)

### 3.1 Retrieval

1. **Sắp xếp variant** theo `priority` giảm dần.
2. Với mỗi variant trong `query_plan.query_variants`, gọi **`live_candidate_search`** (Semantic Scholar + arXiv, giới hạn `max_candidates_per_query`).
3. Nếu `search_mode` là `paper_aware` hoặc `hybrid` và có **`paper_profile`**:
   - Sinh tối đa **3 câu seed ngắn** bằng `paper_profile_seed_queries` (không dùng một chuỗi nén dài).
   - Mỗi seed gọi `live_candidate_search` với `append_topic_description=False`.
4. **Gộp ứng viên** theo khóa dedupe (`paper_dedupe_key`): gộp `matched_query_variants`, giữ relevance/score tốt hơn, abstract dài hơn nếu có.
5. Nếu pool rỗng: fallback một lần với variant đầu hoặc `original_query`, có thể append topic description.

### 3.2 Lọc và scoring

- Loại bài khớp **`excluded_keywords`** (title + abstract).
- Nếu có paper profile (paper_aware/hybrid): embed một lần văn bản profile (`paper_profile_to_search_text`) để dùng cho scoring.
- **Batch `embed_texts`** trên `title + abstract` snippet của từng ứng viên trong pool (khi có paper profile).
- Với từng ứng viên: **`score_variant_components`** (embedding, keyword, facet, paper profile hybrid, relation types, personalization, …) → `relevance_score` (thang hiển thị ~0–100) + **`score_breakdown`**.
- Sắp xếp giảm dần theo `relevance_score`, cắt **`top_k`**.

---

## 4. Query plan và `query_plan_override`

### 4.1 Cấu trúc `QueryPlan` (rút gọn)

- `plan_id`, `research_intent` (mục tiêu, scope, key terms, facets).
- `clarifying_questions`: danh sách câu hỏi (id, question, reason, options, `required`, `expected_answer_type`).
- `query_variants`: mỗi phần tử có `query`, `type`, `priority`, `rationale`, `avoid`.
- `confidence`, `warnings`.

**Ràng buộc:** `query_variants` phải có **ít nhất một** phần tử (validator Pydantic). Nếu không, validate thất bại.

### 4.2 Cách lấy plan trên server (`_query_plan_from_payload_or_llm`)

- Đọc `payload.query_plan_override` vào biến `ov`.
- Nếu **`ov is not None`** (kể cả `{}`): coi client là đang gửi override có chủ đích → **`QueryPlan.model_validate(ov)`**.
  - Lỗi validate → **HTTP 422**, **không** tự động chạy lại LLM (tránh lệch với plan user đã duyệt).
- Nếu `ov` là **`null`/không gửi** (omitted): gọi `build_query_plan` (LLM + sanitize); lỗi thì fallback plan + cảnh báo.

### 4.3 Preview plan: `POST /query-plan`

Body kiểu **`QueryPlanRequest`**: `topic_id`, `original_query`, `search_mode`, `paper_context_id` (khi cần), `relation_types`, `clarifying_answers`, `max_query_variants`.

Luồng: load topic → (optional) extract paper profile → `build_query_plan` → log `QueryPlanLog` → trả `QueryPlanResponse { plan }`. Lỗi LLM thì fallback và thêm warning vào plan.

---

## 5. Request / response search

### 5.1 `SearchRequest` (các trường quan trọng)

| Trường | Ý nghĩa |
|--------|---------|
| `topic_id` | Topic thuộc user hiện tại |
| `query` | Câu hỏi/tìm kiếm (bắt buộc, không blank) |
| `top_k` | Số kết quả tối đa (1–50) |
| `search_mode` | Một trong các mode ở mục 2 |
| `use_personalization` | Có áp profile topic hay không |
| `use_query_planning` | Với `simple_live`: có dùng nhánh plan như `llm_text` hay không |
| `excluded_keywords` | Danh sách từ khóa loại (title/abstract) |
| `ai_extracted_keywords` | Keyword AI gửi kèm để boost trong scoring |
| `paper_context_id` | ID context PDF cho `paper_aware` / `hybrid` |
| `relation_types` | Kiểu quan hệ so với bài gốc (enum trong schema) |
| `clarifying_answers` | Map `question_id` → câu trả lời (string hoặc kiểu khác tùy UI) |
| `max_candidates_per_query` | Giới hạn ứng viên mỗi variant / seed |
| `max_query_variants` | Giới hạn số variant LLM sinh |
| `query_plan_override` | JSON plan đã duyệt từ client; **`null`** = để server replan |

### 5.2 `SearchResponse`

- `query`, `results` (`PaperResult`: provider, title, abstract, scores, `matched_query_variants`, `score_breakdown`, …).
- `search_mode`: mode thực tế (có thể khác payload nếu `simple_live` + planning → hiển thị `llm_text`).
- `query_plan`: có khi dùng nhánh có planning.
- `warnings`: ví dụ fallback plan, lỗi mềm.

---

## 6. Cách dùng trên web (`web/src/App.jsx`)

Luồng đề xuất cho **`llm_text`**, **`paper_aware`**, **`hybrid`**:

1. Chọn topic, nhập query, chọn mode (upload PDF nếu cần).
2. Lần đầu bấm **Search** (hoặc **Preview query plan**): gọi `POST /query-plan`, hiển thị plan, câu hỏi làm rõ, danh sách variant.
3. Trả lời **tất cả** câu hỏi làm rõ (bắt buộc theo UI).
4. Nếu đổi câu trả lời sau khi đã sync snapshot: trạng thái **plan stale** → bấm **Search** lần nữa để **refresh** plan (`/query-plan` lại).
5. Bật/tắt **checkbox từng query variant** (chỉ variant được chọn được gửi trong override).
6. Bấm **Approve query plan**.
7. Bấm **Search** lần nữa: gọi `POST /search` kèm **`query_plan_override`** = plan hiện tại + chỉ các variant được chọn.

Với **`simple_live`** không bật planning: một bước Search trực tiếp `/search` không cần approve.

**Keyword:** có thể **Extract keywords** rồi chọn checkbox trước khi search; các keyword được chọn gửi trong `ai_extracted_keywords`.

---

## 7. Cách gọi API thủ công (ví dụ)

**Bearer token** bắt buộc cho các endpoint trên.

### 7.1 Preview plan

```http
POST /query-plan
Content-Type: application/json
Authorization: Bearer <token>
```

```json
{
  "topic_id": 1,
  "original_query": "robustness of vision transformers under distribution shift",
  "search_mode": "llm_text",
  "paper_context_id": null,
  "relation_types": [],
  "clarifying_answers": {},
  "max_query_variants": 8
}
```

### 7.2 Search có override (sau khi user duyệt plan trên client)

```http
POST /search
Content-Type: application/json
Authorization: Bearer <token>
```

```json
{
  "topic_id": 1,
  "query": "robustness of vision transformers under distribution shift",
  "top_k": 10,
  "search_mode": "llm_text",
  "use_query_planning": true,
  "use_personalization": true,
  "excluded_keywords": [],
  "ai_extracted_keywords": ["distribution shift", "ViT"],
  "clarifying_answers": { "q1": "same problem" },
  "max_candidates_per_query": 20,
  "max_query_variants": 8,
  "query_plan_override": { "...": "full QueryPlan JSON matching schema ..." }
}
```

**Lưu ý:** `query_plan_override` phải là **JSON hợp lệ** đủ field `QueryPlan`. Gửi `{}` sẽ bị **422** (không fallback im lặng).

### 7.3 Search đơn giản (live)

```json
{
  "topic_id": 1,
  "query": "federated learning healthcare",
  "top_k": 10,
  "search_mode": "simple_live",
  "use_query_planning": false,
  "use_personalization": true,
  "excluded_keywords": ["survey"]
}
```

---

## 8. File mã nguồn liên quan (tham chiếu nhanh)

| Khu vực | File |
|---------|------|
| Schema request/response, QueryPlan | `src/research_rag/schemas.py` |
| Endpoint search, query-plan, override | `src/research_rag/api.py` |
| LLM sinh plan | `src/research_rag/clients/openai_client.py`, `src/research_rag/services/query_planning.py` |
| Đa query + hybrid | `src/research_rag/services/multi_query_retrieval.py` |
| Live search + rank | `src/research_rag/services/live_retrieval.py` |
| Điểm số, seed paper, exclusion | `src/research_rag/services/search_scoring.py` |
| UI search | `web/src/App.jsx` |

---

## 9. Gỡ lỗi (debug) thường gặp

| Hiện tượng | Hướng xử lý |
|-------------|-------------|
| 422 trên `/search` với override | Kiểm tra JSON plan đủ field, có ít nhất một `query_variants`, đúng kiểu nested |
| `paper_aware` 400 | Thiếu `paper_context_id` hoặc chưa upload PDF |
| Kết quả ít sau khi loại từ khóa | `simple_live` có over-fetch; các mode plan dùng `contains_excluded_terms` trong pool |
| Plan khác với lần preview | Đảm bảo gửi đúng `query_plan_override` đã approve; không gửi `null` nếu muốn khóa plan |
| Hybrid không có indexed | Xem log `Hybrid indexed leg failed` (Qdrant / `rag_search`) |

---

*Tài liệu phản ánh codebase tại nhánh phát triển multi-search; khi đổi API hoặc UI, nên cập nhật lại mục tương ứng.*
