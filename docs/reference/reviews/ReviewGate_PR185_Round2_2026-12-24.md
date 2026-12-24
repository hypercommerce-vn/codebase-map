<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Review Gate: PR #185 Round 2

- Ngày: 2026-12-24
- PR: https://github.com/hypercommerce-vn/codebase-map/pull/185 (`claude/amazing-meninsky-a28f9f` → `main`), head `58435fd`
- PR class: **Bug fix (Graph only)** → CTO 5D, Designer bỏ qua
- Reviewer: CTO (agent `reviewer`, Opus · high), phiên mới, không được cho biết điểm hay kết luận trước đó

## CTO: 86/100 (A 21 · B 23 · C 19 · D 14 · E 9) → BLOCK, chiều C dưới 20

| # | Mức | Vấn đề | Xử lý |
|---|---|---|---|
| F1 | **chặn** (do bản sửa vòng 1) | Trang `.html` có `class Page extends Base.Row`, `Base` là import đổi tên: `main` trả `unknown`, PR trả `none_found` sai | Đã sửa, tệp `.js` cũng hết |
| F2 | nên sửa (do bản sửa vòng 1) | Python import một hàm dưới hai tên: `none_found` đúng thành `unknown` | Đã sửa |
| F4 | nên sửa (có từ trước) | Lời gọi đứng trước thân hàm vẫn lọt: JSX làm giá trị mặc định của arrow component, dòng đóng tham số, template trong chữ ký, tên gốc trong chữ ký | Đã sửa cả năm dạng |
| F3 | ghi chú | Cảnh báo thừa: kiểu trong chữ ký, generic lồng, `__all__`, thẻ và hàm chung dòng | Đã sửa |
| F6 | ghi chú (có từ trước) | Dòng bắt đầu bằng `import(`, chữ JSX có `//`, chú thích giữa import, `"() {"` trong chữ ký | Đã sửa. Còn lại: hai phạm vi trong một tệp dùng cùng tên mới cho hai tệp khác nhau |
| F5 | ghi chú (có từ trước, ở parser) | `save(this.row, function (err) {` trong thân phương thức bị nhận là khai báo phương thức, nên `save` ra `none_found` sai | Ngoài phạm vi PR, tách việc riêng |

## Cách sửa

Bản sửa vòng 1 mô phỏng lại quy tắc của parser nên lệch với nó. Nay `call_text` trong `typescript_parser.py` trả về đúng phần văn bản mà parser tìm lời gọi, và `mentions.py` hỏi hàm này. Parser không đổi cách chạy: đồ thị giống hệt `main`.

## Kiểm lại sau khi sửa

| Check | Kết quả |
|---|---|
| `pytest`, lint | 1.143 qua, 8 bỏ qua · PASS |
| `call_text` so với lời gọi parser ghi lại, trên app mẫu và npm | 1.043 tệp, 34.224 lời gọi, không tệp nào lệch; có test canh trên 17 app mẫu |
| 9.720 dự án nhỏ sinh tự động (`.jsx`, `.tsx`, `.html`, `.py`), so với `main` | 1.116 ca `none_found` thành `unknown`. 5 ca ngược lại, đều đúng: `put` trỏ tới hàm khác |
| Repo này, 17 app mẫu, npm, pip, pytest, so với `main` | Đồ thị giống hệt, không câu trả lời nào đổi, không mention nào mất |
| Bộ đo 17 app mẫu | Báo an toàn sai 0/129, `baseline.json` không đổi |

## Verdict

**86% (vòng 2), BLOCK → sửa rồi chạy vòng 3.**
