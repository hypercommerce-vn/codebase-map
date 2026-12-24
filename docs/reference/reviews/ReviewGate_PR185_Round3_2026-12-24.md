<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Review Gate: PR #185 Round 3

- Ngày: 2026-12-24
- PR: https://github.com/hypercommerce-vn/codebase-map/pull/185 (`claude/amazing-meninsky-a28f9f` → `main`), head `9be115d`
- PR class: **Bug fix (Graph only)** → CTO 5D, Designer bỏ qua
- Reviewer: CTO (agent `reviewer`, Opus · high), phiên mới, không được cho biết điểm hay kết luận trước đó

## CTO: 77/100 (A 17 · B 22 · C 22 · D 12 · E 4), 2 lỗi chặn

| # | Mức | Vấn đề | Xử lý |
|---|---|---|---|
| B1 | **chặn** (do bản sửa vòng 2) | Import có `/* */` sau một tên, bên dưới có từ khoảng 25 chú thích khối liền nhau: `generate` treo | Đã sửa. 3.000 chú thích: 0,02 giây |
| B2 | **chặn** (do bản sửa vòng 2) | Trang `.html` có `() => class Page extends Base {}` hoặc `@Base` trên thuộc tính: `main` trả `unknown`, PR trả `none_found` sai | Đã sửa, tệp `.js` và `.ts` cũng hết |
| S1 | nên sửa (do bản sửa vòng 2) | Cảnh báo thừa với kiểu TypeScript: `(user: User) =>`, `Promise<User>`, `implements User` | Đã sửa |
| S2 | nên sửa (do bản sửa vòng 2) | Giá trị trong chữ ký `.ts` bị coi là kiểu: `k = on ? 1 : save`, `pick({ a: save })` | Đã sửa |
| S3 | nên sửa (có từ trước) | Decorator trên thuộc tính, `@save() field`, không được tính | Đã sửa |
| S4 | nên sửa (có từ trước) | `<Card.Row />` cạnh một `Card` import đổi tên không được tính | Đã sửa |
| S5 | nên sửa | Danh sách tham số dài đúng 60 dòng: `call_text` lệch parser một dòng | Đã sửa |
| Ghi chú | có từ trước | Chữ JSX có ` // `; tên và `(` ở hai dòng; hai hàm lồng trùng tên; import đổi tên thành `Map`, `Set`; Python có chú thích giữa import | Chưa sửa, hiếm |

## Cách sửa

Lỗi của cả ba vòng có chung gốc: `mentions.py` đoán lại quy tắc của parser. Nay mọi câu hỏi "parser làm gì với chỗ này" nằm trong một mô-đun, `codebase_map/parsers/script_text.py`. Mô-đun này dùng chính các mẫu của parser và có test so với cạnh parser tạo ra. `typescript_parser.py` trở lại giống hệt `main`.

## Kiểm lại sau khi sửa (tự kiểm, chưa có người đọc lại)

| Check | Kết quả |
|---|---|
| `pytest`, lint | 1.236 qua, 8 bỏ qua · PASS |
| Test mới chạy trên mã cũ | Rớt 23 test trên `9be115d`, 32 test trên `main` |
| 7.084 đầu vào của người rà soát, tính số `none_found` | `main` 3.649 → nay 346. Phần lớn còn lại là các dạng ở dòng Ghi chú, còn lại là đầu vào sinh sai cú pháp |
| 9.720 dự án nhỏ của các vòng trước, so với `main` | 1.116 ca `none_found` thành `unknown`, 5 ca ngược lại đều đúng |
| Kiểu hay giá trị, trên 71.998 chữ ký TypeScript sinh tự động | 0 ca sai |
| `ScriptText` so với lời gọi parser ghi lại, trên app mẫu và npm | 1.042 tệp, 33.969 lời gọi, không tệp nào lệch |
| Repo này, 17 app mẫu, npm, pip, pytest, so với `main` | Đồ thị giống hệt, không câu trả lời nào đổi, không mention nào mất |
| Tệp xấu nhất đã thử (300.000 lần nhắc tên trên một dòng) | 2,0 giây; `main` 1,1 giây |
| Bộ đo 17 app mẫu | Báo an toàn sai 0/129, `baseline.json` không đổi |

## Verdict

**77% (vòng 3) → THÔNG BÁO KHẨN.** Đã hết ba vòng theo quy trình và chưa vòng nào đạt 90%: 87 → 86 → 77. Các lỗi chặn và nên sửa đã xử lý, nhưng commit sau vòng 3 chưa ai đọc lại.

Đề xuất trước khi merge: CEO cho thêm một lượt rà soát độc lập, tập trung vào `script_text.py` và phần gọi nó trong `mentions.py`.
