<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Review Gate: PR #176 Round 2

- Ngày: 2026-12-24
- PR: https://github.com/hypercommerce-vn/codebase-map/pull/176 (`claude/sad-diffie-608c44` → `main`), head `ec258b3`
- Title: feat(parser): read JavaScript inside HTML pages
- PR class: **Feature (Parser/Graph only)** → Tester + CTO 5D, Designer bỏ qua (không đổi HTML/D3 exporter)
- Reviewer: CTO (agent `reviewer`, Opus · high), phiên mới, không được cho biết kết luận trước đó

## Tester: PASS

666 test qua · CI 9/9 · graph Python/TS giống hệt `main` · 1.110 trang HTML thật: 9.734 hàm, 0 sai dòng.

## CTO: 85/100 (A 18 · B 23 · C 20 · D 14 · E 10)

Các lỗi vòng 1 đã hết trong ca đã nêu.

| # | Mức | Vấn đề |
|---|---|---|
| N1 | **chặn** | Dấu chấm cuối chú thích `// Lưu dữ liệu.` bị hiểu là `obj.` của dòng kế tiếp: mất lời gọi hoặc đổi tên phương thức. Có từ bản đầu của PR |
| N2 | nên sửa | `<svg><style/>` trước script làm mất mọi hàm |
| N3 | nên sửa | Làm theo lời khuyên cấu hình thì mất hàm của mã đang có |
| N4–N5 | nhỏ | Chú thích cuối dòng nhiều URL thành mã; tổng dài `a+a+…+calc(y)` mất lời gọi |
| N6–N7 | nhỏ | Xoá dòng thư viện nén làm lệch ngoặc, mất hàm của trang cùng thẻ script |

## Verdict

**85% → sửa N1–N7 ở `b4d7e24`**, review vòng 3. Không còn xoá dòng nào của script: đọc trọn rồi chỉ loại hàm của thư viện (tên 1–2 ký tự trên dòng dài).
