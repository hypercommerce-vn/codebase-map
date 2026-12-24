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

**87 × 0,6 + 98 × 0,4 = 91,4% ở vòng 3 → SHIPIT + NOTE theo thang điểm, nhưng còn một lỗi CTO xếp mức chặn.** Lỗi đó đã sửa sau vòng này (`da35c9a`).

## Sửa sau vòng 3, chưa ai đọc lại (`da35c9a`)

Đã hết số vòng cho phép, nên phần này chỉ có test và phép đo của người viết, không có rà soát độc lập.

| Lỗi | Cách sửa |
|---|---|
| CTO 1 (chặn) | Tìm thêm trong văn bản gốc của tệp những chỗ trông như mã dùng cả object hay `this`; thấy thì trả lời `unknown` |
| CTO 2 | Object có `...khác` hoặc `__proto__:` ở cấp ngoài cùng thì trả lời `unknown` |
| CTO 3 | Hai hàm trùng tên cùng độ sâu: `impact` nói rõ còn một hàm khác (hàm mũi tên giữ như `main`) |
| CTO 5 | Viết lại biểu thức chính quy, 20.000 dấu cách đọc xong ngay |

Để lại: CTO 4 (trả lời vẫn an toàn), CTO 6 (tên commit cũ, sửa thì phải ghi đè lịch sử đã đẩy; gộp kiểu squash sẽ mất), CTO 7 (có sẵn trên `main`), hai điểm nhỏ của Designer (cần thiết kế duyệt trước).

Kiểm sau khi sửa: 1.274 test qua, lint đạt; các mẫu của CTO không còn câu `none_found` sai nào; 7.480 tệp thật không đổi hàm, dòng hay lời gọi nào so với bản vòng 3; chín dự án thật cho cùng kết quả như bảng Tester.
