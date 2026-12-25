<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Review Gate: PR #176 Round 3

- Ngày: 2026-12-24
- PR: https://github.com/hypercommerce-vn/codebase-map/pull/176 (`claude/sad-diffie-608c44` → `main`), head `b4d7e24`
- Title: feat(parser): read JavaScript inside HTML pages
- PR class: **Feature (Parser/Graph only)** → Tester + CTO 5D, Designer bỏ qua (không đổi HTML/D3 exporter)
- Reviewer: CTO (agent `reviewer`, Opus · high), phiên mới, không được cho biết kết luận trước đó

## Tester: PASS

672 test qua · CI 9/9 · graph Python/TS giống hệt `main` · khoảng 1.300 trang HTML và 3.900 tệp `.js` thật bọc trong `<script>` so với bộ phân tích JS gốc: cùng hàm, cùng số dòng, không thừa cạnh; cạnh thiếu là lời gọi `obj.ten()`, bỏ có chủ ý.

## CTO: 90/100 (A 21 · B 23 · C 21 · D 15 · E 10), không có lỗi chặn

| # | Mức | Vấn đề | Xử lý |
|---|---|---|---|
| N1 | nên sửa | Trong script có thư viện nén, lời gọi hàm tên 1–2 ký tự (`$`, `el`) trên dòng dài bị mất; vượt ngưỡng thì hàm không sửa cũng bị báo đổi | Đã sửa |
| N2 | nên sửa | Lời khuyên cấu hình là YAML, không dùng được khi máy không có PyYAML | Đã sửa, in JSON |
| N3 | nhỏ | Trang có U+2028, `\f`, `\v`: dấu "ngoài hàm" có thể sai | Ghi vào Known limits |
| N4 | nhỏ | Chú thích dính liền sau chữ số làm mất hàm phía sau | Sửa ca dòng kẻ; ca dòng nhiều URL ghi vào Known limits |
| N5 | nhỏ | Tệp chỉ xuống dòng bằng `\r` bị sai số dòng | Đã sửa |
| N6, N8 | nhỏ | Câu chữ ở mô tả PR và BRIEF | Đã sửa |
| N7 | nhỏ | Commit `ca7c386 wip: docs` không theo Conventional Commits | Squash khi merge |

## Kiểm lại sau khi sửa (phiên thực thi tự kiểm, không chấm lại)

| Check | Kết quả |
|---|---|
| Lint bản CI ghim, `pytest` | PASS · 677 test (61 test mới, chạy thêm trên 3.11 và 3.12) |
| Tái hiện N1, N2, N5 bằng chính kịch bản của reviewer | Hết |
| Đối chiếu lại khoảng 1.300 trang HTML và 3.900 tệp `.js` | Khớp cả hàm, số dòng và dấu vân tay |
| 689 lần sửa ngẫu nhiên một dòng trên 120 trang thật | `snapshot-diff` báo sai 0 lần |
| Khoảng 110 thư viện nén thật dán vào trang | Không cái nào làm mất hàm của trang |

Chưa kiểm: Windows, mở bản đồ trong trình duyệt (exporter không đổi).

## Verdict

**Final = 90% (vòng 3) → SHIPIT + NOTE.** Phần sửa sau vòng 3 chưa có rà soát độc lập, vì quy trình tối đa 3 vòng.
