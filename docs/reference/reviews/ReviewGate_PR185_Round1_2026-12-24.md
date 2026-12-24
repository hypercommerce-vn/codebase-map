<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Review Gate: PR #185 Round 1

- Ngày: 2026-12-24
- PR: https://github.com/hypercommerce-vn/codebase-map/pull/185 (`claude/amazing-meninsky-a28f9f` → `main`), head `141bc8f` (đã gộp `main` tại `28bdaec`)
- Title: fix(impact): count uses in strings and under another name in scripts
- PR class: **Bug fix (Graph only)** → Tester + CTO 5D, Designer bỏ qua (không đổi HTML/D3 exporter)
- Reviewer: CTO (agent `reviewer`, Opus · high), phiên mới, không được cho biết điểm hay kết luận trước đó

## Tester: PASS

| Check | Kết quả |
|---|---|
| `pytest` | 1.077 qua, 8 bỏ qua |
| Lint bản CI ghim (black, isort, flake8) | PASS |
| CI của commit gộp | 9/9 job xanh |
| `generate`, `query`, `impact`, `impact --json`, `search`, `summary` | Chạy đúng; HTML không tải gì từ CDN |
| Ca biên: dự án rỗng, tệp Python sai cú pháp, template JS không đóng, config thiếu nguồn, config không tồn tại | Báo rõ, không crash |
| So với `main` trên repo này và 17 app mẫu | Node, cạnh, danh sách tệp giống hệt; không câu trả lời `impact` nào đổi; thêm 3 mention trên 6.425 |
| Chạy lại với hạt băm khác | Cùng kết quả |

Bot PR: rủi ro **Unknown**, 2 hàm thêm hoặc sửa, 3 hàm phụ thuộc; bot không đếm được mã nằm ngoài hàm của `mentions.py`.

## CTO: 87/100 (A 22 · B 21 · C 21 · D 14 · E 9), không có lỗi chặn

Reviewer thử 134 đầu vào `.js`, `.ts`, `.tsx`, `.py`, `.html`: không ca nào `main` trả đúng mà PR trả `none_found` sai.

| # | Mức | Vấn đề | Xử lý |
|---|---|---|---|
| N1 | nên sửa (có từ trước) | Hai import đổi tên từ cùng một tên gốc, một cái không dò được đường dẫn (`GET as put` từ `./a.js`, `GET as keep` từ `@acme/b`): cái kia bị coi là đã biết, `impact` ra `none_found` sai | Đã sửa, xét từng cặp tên gốc và tên mới, cả Python |
| N2 | nên sửa (có từ trước) | Import đổi tên được gọi trong tham số, `function go(cb = put(1)) {`: parser không đọc lời gọi ở đó, `impact` ra `none_found` sai | Đã sửa, cả method, constructor, JSX, trang HTML |
| G1–G3 | ghi chú | Nhiễu do PR: tên trong `__all__`, `emit("save")`, chuỗi trùng tên import đổi | Chấp nhận, nghiêng về phía an toàn |
| | ghi chú (có từ trước) | Các ca hiếm: xuống dòng giữa tên và `(`, import chung dòng với mã, `const { save: put = 1 } = require(...)`, `'api.save.call(null)'`, chuỗi thường lồng trong f-string | Chưa sửa |

## Kiểm lại sau khi sửa

| Check | Kết quả |
|---|---|
| `pytest`, lint | 1.095 qua, 8 bỏ qua · PASS |
| 28 biến thể của N1, N2 và ca đối chứng | Đúng hết; các ca đối chứng vẫn ra `none_found` hoặc `affected` không kèm cảnh báo |
| Nhiễu so với trước khi sửa: repo này, 17 app mẫu, npm, pip, pytest | Không câu trả lời nào đổi; thêm 1 mention (pip) |

## Verdict

**87% (vòng 1) → sửa rồi chạy vòng 2.**
