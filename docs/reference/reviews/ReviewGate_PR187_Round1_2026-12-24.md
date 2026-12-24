<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Review Gate: PR #187 Round 1

- Ngày: 2026-12-24
- PR: https://github.com/hypercommerce-vn/codebase-map/pull/187 (`fix/parser-nested-template` → `main`), head `830c2a9`
- PR class: **Bug fix (Parser)** → Tester + CTO 5D, Designer bỏ qua vì không đổi HTML hay D3.js
- Reviewer: CTO (agent `reviewer`, Opus · high), không được cho biết điểm hay lỗi của ba vòng rà soát trước khi mở PR
- Trong lúc gate chạy, PR #178 vào `main` (`1bff0e1`) và làm #187 xung đột. `main` mới đã được gộp vào nhánh, giữ cả hai phía; mọi số đo bên dưới là trên bản gộp.

## Tester: PASS

| Check | Kết quả |
|---|---|
| Lint bản CI ghim, `pytest` | PASS · 1.352 test, 8 bỏ qua |
| CLI trên dự án mẫu, dự án rỗng, tệp sai cú pháp, đường dẫn sai, thiếu cấu hình | đúng, thông báo rõ |
| Bản đồ HTML trong Chrome, không có mạng | hiện đủ, không lỗi console |
| 20.686 tệp JS/TS so với trình biên dịch TypeScript | 29 tệp đổi so với `main`: bỏ 133 hàm giả, sửa 7 dòng kết thúc, không mất hàm thật nào |
| Repo này, 17 app mẫu, một dự án React thật | đồ thị không đổi |

Có sẵn trên `main`: nguồn thiếu `path` trong cấu hình in ra traceback thay vì lời hướng dẫn.

## CTO: 84/100, chặn (A 21 · B 22 · C 20 · D 12 · E 9)

| # | Mức | Vấn đề |
|---|---|---|
| 1 | **chặn** | Bản gộp có hai hằng cùng tên `_WORD`. Hằng của #187 ghi đè hằng của #178, nên hàm được dùng ngay trên dòng khai báo (`const save = function () {}; later(save);`) ra `none_found` sai. Git, lint, test và CI không báo, vì test cũ chỉ dùng tên một chữ cái |
| 2 | nhỏ | Mất phương thức khi giá trị mặc định là hàm nằm sâu hai tầng ngoặc: `run({ a, b: { c = function () {` |

Ghi chú: `` const f = (x) => `...nhiều dòng...` `` bị ghi kết thúc ở dòng đầu, `main` cũng vậy.

## Verdict

❌ **BLOCKED** (84%, còn lỗi chặn). Cả hai lỗi sửa ở `42621a2`: 6 test mới rớt trên `830c2a9`.
