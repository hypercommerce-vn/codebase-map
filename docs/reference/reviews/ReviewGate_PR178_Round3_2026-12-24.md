<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Review Gate: PR #178 Round 3 (vòng cuối)

- Ngày: 2026-12-24
- PR: https://github.com/hypercommerce-vn/codebase-map/pull/178 (`claude/recursing-bohr-cbea43` → `main`), head `a76c59e`
- PR class: **Feature (Parser + Exporter)** → Tester + CTO 5D + Designer 5D
- Reviewer: CTO (agent `reviewer`, Opus · high) và Designer (Sonnet · medium), phiên mới, không được cho biết điểm hay lỗi của các vòng trước. Phiên CTO bị ngắt một lần vì mất mạng, sau đó chính phiên đó chấm tiếp.

## Tester: PASS

| Check | Kết quả |
|---|---|
| Lint bản CI ghim, `pytest`, CI | PASS · 1.228 test · CI 9/9 |
| Chín dự án TS/JS thật, so câu trả lời `impact` với `main` | 27.584/27.585 hàm giữ nguyên, 1 hàm `unknown` → `affected`; không hàm mới nào ra `none_found` |
| 7.480 tệp thật, so với `main` | thêm 4.028 hàm; 1 hàm đổi tên cho đúng chủ, không mất lời gọi thật nào |
| So với trình biên dịch TypeScript | thư viện 2.730/2.739 hàm khớp tên và dòng · mã tự viết 616/616 |
| Dự án mẫu trong `tests/` | 174 → 176 node, 659 → 664 cạnh, không mất gì |

## CTO: 87/100 (A 22 · B 21 · C 21 · D 14 · E 9)

| # | Mức | Vấn đề |
|---|---|---|
| 1 | **chặn** | Object được dùng cả cụm ở chỗ bộ đọc chuỗi hiểu nhầm (hai dấu nháy đơn trong chữ JSX, `/` trong chữ JSX, template literal lồng nhau): hàm trong đó ra `none_found` sai. Hiếm: 0 lần trong 3.386 object có hàm ở mã thật |
| 2 | nên sửa | `{ ...Emitter.prototype, onChange() {} }`: thư viện ngoài có thể gọi `this.onChange()`, nhưng `impact` ra `none_found` |
| 3 | nên sửa | Hai hàm trùng tên ở cùng độ sâu đè nhau mà `impact` không nói |
| 4 | nhỏ | Kiểu khai báo trải trên nhiều dòng thì không nhận hàm nào (an toàn: trả lời `unknown`) |
| 5 | nhỏ | `function` theo sau là hàng trăm dấu cách mà không có `(` (mã hỏng) làm biểu thức chính quy chạy lâu |
| 6 | nhỏ | Một commit của nhánh tên `wip: docs`, sai Conventional Commits |
| 7 | nhỏ | Chữ JSX có `//` làm hàm thường ra `none_found` sai (có sẵn trên `main`, ngoài PR) |

CTO đo thêm trên 27.800 tệp thật so với cây cú pháp TypeScript: khoảng 99,7% trong 21.521 hàm thuộc ba kiểu mới đúng dòng đầu và dòng cuối, không hàm nào sai chỗ kết thúc, không thấy câu `none_found` mới nào sai. Thời gian đọc mã tăng khoảng 17%.

## Designer: 98/100 (A 25 · B 24 · C 20 · D 19 · E 10)

| # | Mức | Vấn đề |
|---|---|---|
| 1 | nhỏ | Dòng `object.hàm` quá dài bị cắt ở đuôi, đúng phần tên hàm; rê chuột thì thấy id đầy đủ |
| 2 | nhỏ | Nhãn trên đồ thị và khung chi tiết chỉ ghi `save` (nhãn ngắn có sẵn) |

Có sẵn trên `main`: tên dài đè lên nút × của khung chi tiết; thanh công cụ đè chú giải; dòng phương thức của lớp không có chú thích khi rê chuột.

## Verdict

**87 × 0,6 + 98 × 0,4 = 91,4% ở vòng 3 → SHIPIT + NOTE theo thang điểm, nhưng còn một lỗi CTO xếp mức chặn.** Lỗi đó được sửa sau vòng này; phần sửa ghi ở mục dưới.
