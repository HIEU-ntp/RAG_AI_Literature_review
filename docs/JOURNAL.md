# Weekly Journal

Ghi lại hành trình xây dựng sản phẩm mỗi tuần — những gì đã làm, học được gì, AI giúp như thế nào.

> **Cập nhật mỗi cuối tuần** (trước khi tạo PR). Không cần dài, chỉ cần thật.

---

## Template

```markdown
## Tuần N — DD/MM/YYYY

### Đã làm
-

### Khó nhất tuần này
-

### AI tool đã dùng
| Tool | Dùng để làm gì | Kết quả |
|---|---|---|
| Claude Code | | |

### Học được
-

### Nếu làm lại, sẽ làm khác
-

### Kế hoạch tuần tới
-
```

---

## Tuần 2 — 07/04/2026

### Đã làm
- Hoàn thiện MVP v0.1 cho hệ thống gợi ý đề tài nghiên cứu bằng RAG.
- Xây dựng backend FastAPI đa người dùng: đăng ký/đăng nhập, tạo topic, tìm kiếm paper, reading list, annotation, export citation.
- Tích hợp nguồn dữ liệu Semantic Scholar, arXiv và library catalog, đồng thời thêm fallback seed data để test local.
- Thiết kế cơ chế cá nhân hoá tìm kiếm theo hành vi user: lưu search/save/annotation/export, tạo user profile và rerank kết quả.
- Thêm trang quản trị user cho admin: xem danh sách user, cập nhật quyền, kích hoạt/vô hiệu hoá và xoá user.
- Fix các lỗi vận hành quan trọng: `.env` path resolution, arXiv URL HTTP→HTTPS, Streamlit secrets, reset DB và xử lý login/401/500.
- Push code lên branch `feature/initial-setup` để chuẩn bị review và làm PR.

### Khó nhất tuần này
- Dữ liệu local ban đầu bị lệch schema do backend mở nhầm file SQLite theo cwd, gây lỗi `no such column: users.is_admin`.
- Semantic Scholar free tier bị rate limit, arXiv ban đầu dùng HTTP nên bị redirect 301.
- Khi thêm admin page, cần xử lý nhiều ràng buộc an toàn như không xoá admin cuối cùng, không tự xoá tài khoản đang đăng nhập.

### AI tool đã dùng
| Tool | Dùng để làm gì | Kết quả |
|---|---|---|
| GitHub Copilot | Thiết kế kiến trúc RAG, viết và sửa backend/frontend, debug lỗi database và auth | Rút ngắn thời gian dựng MVP và fix lỗi vận hành |

### Học được
- Với MVP đa người dùng, nên giữ luồng core đơn giản và ổn định trước, rồi mới thêm cá nhân hoá và admin controls.
- Dữ liệu hành vi user có thể dùng hiệu quả cho personal ranking mà không cần chuyển sang full agent.
- Các lỗi vận hành nhỏ như path `.env`, redirect URL hay cwd của SQLite có thể làm hỏng toàn bộ trải nghiệm đăng nhập/tìm kiếm.

### Nếu làm lại, sẽ làm khác
- Thiết kế migration DB sớm hơn thay vì để SQLite tự tạo schema rồi vá dần.
- Tách phần admin và personalisation thành module riêng ngay từ đầu để dễ kiểm thử hơn.
- Chuẩn hoá logging/debug sớm để bắt lỗi 500 nhanh hơn.

### Kế hoạch tuần tới
- Hoàn thiện UI/UX cho admin page và thêm xác nhận khi xoá user.
- Tinh chỉnh personalization ranking để ưu tiên paper user đã save và annotate.
- Chuẩn bị tài liệu demo + sơ đồ kiến trúc để báo cáo với lead/instructor.

## Ví dụ

### Tuần 1 — 31/03/2026

**Thành viên:** Nguyễn Văn A, Trần Thị B, Lê Văn C

#### Đã làm
- Setup project TypeScript + cấu hình `.env`
- Xây dựng agent loop cơ bản: nhận input → gọi Claude API → in output
- Thêm tool `search_web` đầu tiên (dùng Brave Search API)
- Viết README cho repo nhóm

#### Khó nhất tuần này
- Tool call response của Claude trả về sai format — mất 2 tiếng debug mới phát hiện ra thiếu `"type": "tool_result"` trong message history.
- Lần đầu dùng TypeScript nên type error khá nhiều, phải học cách dùng `as` và generic.

#### AI tool đã dùng
| Tool | Dùng để làm gì | Kết quả |
|---|---|---|
| Claude Code | Giải thích Anthropic tool use API, debug message format | Giải quyết được bug trong 15 phút |
| Cursor | Autocomplete TypeScript types | Tiết kiệm khoảng 30% thời gian gõ |

#### Học được
- Tool use trong Claude hoạt động theo vòng lặp: model gọi tool → app trả kết quả → model tiếp tục. Cần giữ đúng message history.
- `zod` rất hữu ích để validate tool input schema.
- Nên đặt timeout cho API call ngay từ đầu, không để sau mới thêm.

#### Nếu làm lại, sẽ làm khác
- Setup TypeScript strict mode ngay từ đầu thay vì thêm sau (refactor mệt hơn).
- Viết unit test cho `parseToolCall()` trước khi tích hợp vào agent loop.

#### Kế hoạch tuần tới
- Thêm tool `read_file` và `write_file`
- Implement memory: lưu conversation history vào file JSON
- Thử chạy agent giải 1 bài tập thực tế

---

### Tuần 2 — 07/04/2026

**Thành viên:** Nguyễn Văn A, Trần Thị B, Lê Văn C

#### Đã làm
- Thêm tool `read_file`, `write_file`, `list_dir`
- Agent có thể tự đọc file trong repo và đề xuất refactor
- Implement conversation memory: lưu 20 message gần nhất
- Thử nghiệm: cho agent tự fix 3 bug đơn giản → thành công 2/3

#### Khó nhất tuần này
- Memory bị lỗi khi conversation quá dài (vượt context window). Phải implement sliding window: chỉ giữ system prompt + 20 message gần nhất.
- Agent đôi khi loop vô hạn khi tool trả lỗi — chưa có stop condition tốt.

#### AI tool đã dùng
| Tool | Dùng để làm gì | Kết quả |
|---|---|---|
| Claude Code | Thiết kế sliding window memory, review code agent loop | Phát hiện thêm edge case khi tool throw exception |
| Gemini CLI | So sánh approach lưu memory: file JSON vs SQLite | Tư vấn dùng JSON cho prototype, SQLite khi cần query |

#### Học được
- Context window là resource có hạn — cần thiết kế memory strategy từ sớm.
- Stop condition quan trọng không kém gì agent logic: `max_iterations`, `no_new_tool_calls`, `explicit_done`.
- AI agent review code của mình rất có ích: Claude Code tìm ra 2 potential null pointer mà mình bỏ sót.

#### Nếu làm lại, sẽ làm khác
- Viết interface `Memory` trước, rồi implement sau — thay vì hard-code array từ đầu.
- Log tất cả tool call ra file ngay từ đầu để debug dễ hơn.

#### Kế hoạch tuần tới
- Fix vòng lặp vô hạn: thêm `max_iterations = 10`
- Thêm tool `run_tests` để agent tự kiểm tra code sau khi sửa
- Demo cho instructor cuối tuần
