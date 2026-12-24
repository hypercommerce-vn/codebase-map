<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Rà soát thêm: PR #176 (sau vòng 3 của review gate)

- Ngày: 2026-12-24
- PR: https://github.com/hypercommerce-vn/codebase-map/pull/176 (`claude/sad-diffie-608c44` → `main`)
- Lý do: phần sửa sau vòng 3 chưa có ai ngoài tác giả đọc, và PR #183 (`impact` ba trạng thái) vừa vào `main`, sửa đúng những phần mà PR này dựa vào. CEO yêu cầu rà soát thêm trước khi duyệt.
- Người rà soát: agent `reviewer` (Opus · high), phiên mới, không được cho biết kết luận hay điểm của ba vòng trước. Người sửa: phiên thực thi (Opus 5.6).

## Trước khi rà soát: gộp `main` và thử hai phần cùng nhau (`6abf9c6`, `a62c43e`)

Gộp không xung đột, nhưng thử thật thấy ba lỗi, đều đã sửa:

| Vấn đề | Nguồn gốc |
|---|---|
| Trang gọi hàm import ở ngoài mọi hàm (`import { start } from "./app.js"; start()`) thì mất lời gọi | Có sẵn trong PR này, ba vòng trước bỏ sót |
| Hai trang khai báo hàm trùng tên: dòng khai báo bị liệt kê là "chỗ chưa nối được" | Giao giữa hai PR |
| Bản đồ do công cụ xuất, lưu ngoài thư mục kết quả, bị dò như mã nguồn | Có từ #183 |

## Lượt 1, head `a62c43e`: 88/100 (A 21 · B 24 · C 22 · D 12 · E 9), đề nghị chặn

| # | Mức | Vấn đề | Xử lý (`9e8089e`) |
|---|---|---|---|
| 1 | **chặn** | `impact` trả lời "none found" cho hàm mà trang có dùng (`api.save()`), khi trang có hàm trùng tên. `main` trả lời "unknown" | Đã sửa: mỗi script được dò theo quy tắc của tệp `.js`, markup dò riêng |
| 2 | nên sửa | Hàm của trang thắng tên được import, nên cạnh nối nhầm | Đã sửa |
| 3 | nhỏ | `<!--` trong script che mất nơi dùng phía dưới | Đã sửa |
| 4 | nhỏ | Import trong script không được đọc (`type="text/typescript"`) không được tính | Đã sửa |
| 5 | nhỏ | Hàm khai báo ở hai script bị liệt kê thừa | Đã sửa |

## Lượt 2, head `9e8089e`: **94/100** (A 23 · B 24 · C 24 · D 13 · E 10), không có lỗi chặn

Cả năm lỗi của lượt 1 đã hết. Còn năm mẫu hẹp vẫn ra "none found" sai:

| # | Mức | Vấn đề | Xử lý (`5f15bb1`) |
|---|---|---|---|
| N1 | nên sửa | Hai script trên cùng một dòng, script đầu khai báo hàm trùng tên | Đã sửa |
| N2 | nên sửa | `{{ total(cart) }}` nằm trong script | Đã sửa |
| N3 | nhỏ | Lời gọi trong chuỗi (`'<b onclick="api.save()">'`), hàm import đổi tên rồi truyền đi | Đã sửa cho trang HTML; tệp `.js` cũng sai như vậy từ #183, để PR riêng |
| N4 | nhỏ | Import không nối được tới tệp nào, cạnh script khác có hàm trùng tên | Đã sửa |
| N5 | nhỏ | Import viết trong `<pre>` ghi đè import thật | Đã sửa |

## Kiểm trên bản cuối `5f15bb1` (phiên thực thi tự kiểm, không chấm lại)

| Check | Kết quả |
|---|---|
| Lint bản CI ghim, `tests/codebase_map` | PASS · 934 test, 8 bỏ qua; 80 test cho HTML, chạy thêm trên 3.11 và 3.12 |
| Ví dụ của lỗi 1 đến 5 và N1 đến N5, bằng chính kịch bản của người rà soát | Hết |
| Kết quả Python/TS của repo này và 17 ứng dụng mẫu | Giống `main`, chỉ khác lý do của trang `.html` chưa cấu hình: `not_in_sources` thay cho `unsupported` |
| Đổi tệp `.js` thật có import thành trang HTML | Không hàm nào đổi câu trả lời |
| Khoảng 770 chương trình sinh ngẫu nhiên, đặt trong trang và trong `.js` | Không ca nào `.js` nói "unknown" mà trang nói "none found" |
| Khoảng 2.700 trang sinh ngẫu nhiên, cài sẵn một nơi dùng thật | "none found" sai: 0, trừ một mẫu thử viết sai (gọi `api` mà không import) |
| Khoảng 1.400 trang HTML và 3.900 tệp `.js` thật | Khớp bộ phân tích JS gốc về hàm, số dòng, dấu vân tay |

Chưa kiểm: Windows, mở bản đồ trong trình duyệt (exporter không đổi).

## Kết luận

**94/100, không còn lỗi chặn.** Năm mẫu N1 đến N5 được sửa sau lượt 2 và chưa có người khác đọc lại.
