<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Review Gate: PR #184 Round 2

- Ngày: 2026-12-24 · head `928ac69` · 72% → 83%

## Tester: PASS

Lint sạch, 929 test qua. Các kịch bản bash và 34 PR mẫu đúng mức mong đợi. CI chưa chạy ở head này vì `main` vừa có PR #176, gây xung đột ở `project/board.html`.

## CTO: 50/60 = 83% (A 22/25 · C 21/25 · E 7/10)

Năm mục vòng 1 đã hết; quét 206 ca xoá hàm: 0 ca Low.

| # | Mức | Phát hiện |
|---|---|---|
| 1 | Chặn (quy trình) | Xung đột với `main`, chưa có CI |
| 2 | Nên sửa | Hàm bị xoá còn được gọi qua mô-đun, hoặc `__init__` bị xoá, khi nơi khác có hàm trùng tên: vẫn ra Low |
| 3 | Nên sửa | Hàm bị thay bằng phép gán hoặc import ở cuối tệp: vẫn ra Low |
| 4 | Nên sửa | Bỏ một trong hai `import a.b`, `import a.c`: vẫn ra Low |
| 5 | Nên sửa | Hằng số mới đọc biến môi trường có thể làm hỏng tệp khi import: vẫn ra Low |
| 6 | Nhỏ | Chuyển mã sản phẩm vào `tests/` bị coi là test |
| 7 | Nhỏ | Tệp lỗi cú pháp làm mọi hàm trong đó bị đếm là "removed" |
| 8 | Nhỏ | Hai câu trong mô tả PR chưa khớp mã |
| 9 | Nhỏ | Board và BRIEF chưa theo head mới |

## Verdict

❌ Dưới 90%. Đã gộp `main` ở `df7f012` và sửa các mục 2 đến 7 ở `18971c2`; mục 8 và 9 sửa cùng báo cáo này.
