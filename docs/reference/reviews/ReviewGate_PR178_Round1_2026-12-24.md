<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Review Gate: PR #178 Round 1

- Ngày: 2026-12-24
- PR: https://github.com/hypercommerce-vn/codebase-map/pull/178 (`claude/recursing-bohr-cbea43` → `main`), head `a44e1a3`
- Title: feat(parser): find functions written as values in JS and TS
- PR class: **Feature (Parser + Exporter)** → Tester + CTO 5D + Designer 5D
- Reviewer: CTO (agent `reviewer`, Opus · high) và Designer (Sonnet · medium), phiên mới, không được cho biết kết luận trước đó

## Tester: PASS

| Check | Kết quả |
|---|---|
| Lint bản CI ghim, `pytest`, CI | PASS · 1.024 test · CI 9/9 |
| Chín dự án TS/JS thật, so câu trả lời `impact` với `main` | 27.584/27.585 hàm giữ nguyên, 1 hàm `unknown` → `affected`; không hàm mới nào ra `none_found` |
| 1.664 trang HTML thật | thêm 693 hàm, không mất hàm nào |
| Dự án mẫu trong `tests/` | 174 → 176 node, 659 → 664 cạnh, không mất gì |
| Thư mục trống · thiếu cấu hình · tệp hỏng cú pháp | Có thông báo, không crash |
| Bản đồ HTML mở trong trình duyệt | Vẽ đúng, console không có lỗi |

Có sẵn trên `main`, không do PR: cấu hình thiếu `sources` cho bản đồ rỗng mà không báo gì.

## Impact Analysis

| Metric | Value |
|---|---|
| Changed files · nodes | 13 · 253 (tính theo tệp) |
| Impact zone | 9 |
| Risk | 🟢 Low |

## CTO: 77/100 (A 18 · B 20 · **C 17** · D 13 · E 9)

| # | Mức | Vấn đề |
|---|---|---|
| 1 | **chặn** | Biểu thức chính quy ngay sau `=>` có ngoặc lẻ: hàm này nuốt hàm kế, `impact` ra `none_found` sai |
| 2 | **chặn** | `this[c]()` trong `debounce(function …)`, trong tên có nháy hoặc tên tính ra: object không được coi là dùng cả cụm, `none_found` sai |
| 3 | **chặn** | `window.save = () => save(1)` chiếm chỗ của hàm `save` có sẵn trong tệp |
| 4 | nên sửa | Dấu phẩy trong `http<Req, Res>()` cắt cụt thân hàm, mất cạnh gọi |
| 5 | nên sửa | `require(['x'], …)` của AMD khiến script thường bị coi là module, `none_found` sai |
| 6 | nên sửa | Ngoặc lẻ trong chữ JSX: hàm này nuốt hàm kế |
| 7 | nên sửa | Một dòng dài có hàng nghìn hàm: 17 giây (`main` 0,06 giây) |
| 8 | nên sửa | `this` trong hàm mũi tên của object bị nối nhầm vào chính object |
| 9–11 | nhỏ | Object cục bộ được nối từ hàm khác; kiểu trả về `x is { … }`; tệp hỏng cú pháp chạy chậm |

## Designer: 96/100 (A 25 · B 25 · C 19 · D 17 · E 10)

| # | Mức | Vấn đề |
|---|---|---|
| 1 | nên sửa | Thanh bên chỉ ghi tên phương thức: `save` của hai object trông giống hệt nhau |
| 2 | nhỏ | Phương thức của object đứng sau mọi hàm độc lập |

Có sẵn trên `main`: tên dài làm thanh bên cuộn ngang; thanh công cụ đè chú giải ở bề rộng khoảng 1.024 px; thanh bên che bản đồ trên máy tính bảng và điện thoại.

## Verdict

**77 × 0,6 + 96 × 0,4 = 84,6%, chiều C dưới 20 → AUTO BLOCK.** Đã chạy lại và xác nhận đủ 11 lỗi. Sửa cả 11 cùng điểm 1 của Designer, rồi review vòng 2:

- Phần tìm hàm viết dạng giá trị tách sang `codebase_map/parsers/function_values.py`. Mỗi tệp chỉ đọc ngoặc một lần, hiểu chữ JSX và kiểu trong `<…>`.
- Object chưa đóng ngoặc: không đoán phạm vi hàm, bỏ qua như `main`.
- Trong lúc sửa phát hiện phép thử phá mã của lượt trước có một test luôn rớt trong bản sao, nên kết quả "bắt đủ" khi đó không đáng tin. Đã chạy lại với bản đối chứng và thêm test cho các quy tắc còn trống.
