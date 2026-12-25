<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Review Gate: PR #176 Round 1

- Ngày: 2026-12-24
- PR: https://github.com/hypercommerce-vn/codebase-map/pull/176 (`claude/sad-diffie-608c44` → `main`), head `7162b90`
- Title: feat(parser): read JavaScript inside HTML pages
- PR class: **Feature (Parser/Graph only)** → Tester + CTO 5D, Designer bỏ qua (không đổi HTML/D3 exporter)
- Reviewer: CTO (agent `reviewer`, Opus · high), phiên mới, không được cho biết kết luận trước đó

## Tester: PASS

| Check | Kết quả |
|---|---|
| Lint bản CI ghim, `pytest`, CI | PASS · 613 test · CI 9/9 |
| Dự án Python/TS sẵn có (repo này và một dự án lớn 359 tệp) | Node và cạnh giống hệt `main` |
| 104 trang HTML thật | 377 hàm, 0 sai dòng, 0 lỗi, không trang nào quá 1 giây |
| Thư mục trống · đường dẫn sai · script hỏng cú pháp | Có thông báo, không crash |
| `query`, `impact`, `search`, `summary` trên trang HTML | Đúng |

Có sẵn trên `main`, không do PR: nguồn thiếu `path` trong cấu hình gây `KeyError`; tệp Python sai cú pháp bị bỏ qua mà không cảnh báo.

## Impact Analysis

| Metric | Value |
|---|---|
| Changed nodes | 11 thêm · 0 xoá · 4 đổi thân (`detect_languages`, `_process_source`, `_load_generate_config`, `GraphBuilder`) |
| Risk | 🟢 Low |

## CTO: 84/100 (A 18 · B 23 · C 20 · D 14 · E 9)

| # | Mức | Vấn đề |
|---|---|---|
| 1 | **chặn** | Dòng dài viết gọn (`r=>r.x`) bị coi là mã nén và bị xoá: mất cạnh, mất hàm, `snapshot-diff` không báo sửa đổi |
| 2 | nên sửa | Hai thẻ script có hàm trùng tên: sửa hàm đầu không được báo |
| 3 | nên sửa | HTML hoặc dữ liệu dồn trên một dòng chạy hàng chục giây |
| 4 | nên sửa | Xung đột với `main` |
| 5 | nên sửa | Không có cấu hình: một tệp `.min.js` bên cạnh làm trang bị bỏ qua mà không báo |
| 6–13 | nhỏ | `<svg><title/>`, `<!--` trong thuộc tính, `srcdoc`; dòng kẻ `====`; `.HTM`; U+2028; cảnh báo chỉ hiện lần đầu; chú thích sai; sửa CSS hiện là "ngoài hàm"; một commit không theo Conventional Commits |

## Verdict

**84% → sửa 1–6, dòng kẻ và `.HTM` ở `ec258b3`** (gộp `main` ở `6fb4941`), review vòng 2.
