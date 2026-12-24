<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Review Gate: PR #184 Round 1

- Ngày: 2026-12-24 · head `b8a7950` · loại: sửa lỗi CI, không đổi giao diện sản phẩm (Designer bỏ qua, CTO chấm A, C, E)

## Tester: PASS

- Lint sạch, 905 test qua, CI 9/9.
- Lệnh `generate`, `query`, `impact`, `search`, `summary`, `diff` chạy đúng; dự án rỗng, tệp lỗi cú pháp, thiếu cấu hình, thiếu bản đồ đều xử lý đúng.
- 40 kịch bản chạy các bước bash của workflow trên merge commit thử: đúng mức mong đợi.

## CTO: 43/60 = 72% (A 19/25 · C 15/25 · E 9/10)

C dưới 20 nên tự động chặn.

| # | Mức | Phát hiện |
|---|---|---|
| 1 | Chặn | Xoá một hàm mà nơi khác còn gọi hoặc import vẫn ra "🟢 Low". Quét 206 hàm và lớp: 44 ca sai |
| 2 | Nên sửa | So import bỏ qua tên gọi tắt và import che tên có sẵn |
| 3 | Nên sửa | Dòng ghi chú `# HC-AI` ngoài hàm cũng gây Unknown |
| 4 | Nhỏ | Lý do sai khi chuyển hàm sang tệp khác |
| 5 | Nhỏ | "Low" khi PR còn đổi mã bot không đọc |

## Verdict

❌ **BLOCKED.** Đã sửa cả 5 mục ở `928ac69`.
