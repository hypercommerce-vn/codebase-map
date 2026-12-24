<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Review Gate: PR #178 Round 2

- Ngày: 2026-12-24
- PR: https://github.com/hypercommerce-vn/codebase-map/pull/178 (`claude/recursing-bohr-cbea43` → `main`), head `3c3e215`
- PR class: **Feature (Parser + Exporter)** → Tester + CTO 5D + Designer 5D
- Reviewer: CTO (agent `reviewer`, Opus · high) và Designer (Sonnet · medium), phiên mới, không được cho biết điểm hay lỗi của vòng trước

## Tester: PASS

| Check | Kết quả |
|---|---|
| Lint bản CI ghim, `pytest`, CI | PASS · 1.169 test · CI 9/9 |
| Chín dự án TS/JS thật, so câu trả lời `impact` với `main` | 27.584/27.585 hàm giữ nguyên, 1 hàm `unknown` → `affected`; không hàm mới nào ra `none_found` |
| 7.480 tệp thật (trang HTML, thư viện, mã tự viết), so với `main` | thêm 4.050 hàm; 1 hàm đổi tên cho đúng chủ, không mất lời gọi thật nào |
| So với trình biên dịch TypeScript | thư viện 2.730/2.739 hàm khớp tên và dòng · mã tự viết 616/616 |
| 20.000 chương trình sinh ngẫu nhiên có đáp án | 84 sai, đều do dấu nháy trong chữ JSX cùng dòng với một dấu nháy khác (có sẵn trên `main`) |

## CTO: 89/100 (A 21 · B 24 · C 21 · D 14 · E 9)

| # | Mức | Vấn đề |
|---|---|---|
| 1 | **chặn** | `const r = { day() {…}, week() {…} }[k]()`: object bị tra bảng ngay sau `}`, hàm trong đó ra `none_found` sai |
| 2 | **chặn** | `const lam = function …` nằm trong một callback chiếm chỗ của hàm `lam` ở ngoài |
| 3 | **chặn** | `customElements.define(` hoặc `typeof exports` khiến script thường bị coi là module, `none_found` sai (gốc có sẵn trên `main`) |
| 4 | nên sửa | Tệp có hàng nghìn object chạy chậm: 10.000 object mất hàng chục giây |
| 5 | nhỏ | Mã sai cú pháp với hàng trăm dấu cách sau `(x) :` làm biểu thức chính quy chạy rất lâu |
| 6 | nhỏ | Chỗ đã nối vẫn nằm trong danh sách "chưa nối được" khi trùng tên (có sẵn) |
| 7 | nhỏ | `init.bind(this)` luôn được coi là vô hại |
| 8 | nhỏ | Template literal lồng nhau có ngoặc lẻ ở hai hàm liền nhau (có sẵn) |
| 9 | nhỏ | Một dòng 89 ký tự trong tệp test (có sẵn, CI không lint `tests/`) |

## Designer: 97/100 (A 25 · B 23 · C 20 · D 19 · E 10)

| # | Mức | Vấn đề |
|---|---|---|
| 1 | nên sửa | Tên dài ở thanh bên không được cắt bằng `…` như thiết kế đã duyệt; tên object đứng trước làm tên dài thêm |
| 2 | nhỏ | Khung chi tiết ghi `save`, cây ghi `App.save` (phương thức của lớp cũng vậy) |
| 3 | nhỏ | Hai object trùng tên ở hai tệp cho hai dòng giống nhau |

Có sẵn trên `main`: thanh công cụ đè chú giải ở bề rộng 1.024 px; tắt hết bộ lọc thì cây không có trạng thái rỗng.

## Verdict

**89 × 0,6 + 97 × 0,4 = 92,2%, còn ba lỗi chặn → sửa rồi review vòng 3.** Cả ba đã chạy lại và xác nhận. Sửa 1–5, 7 của CTO và 1, 3 của Designer.
