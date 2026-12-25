<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Review Gate: STACK-103, phần JS/TS

- Ngày: 2026-12-25 · nhánh `feat/stack-103-values-js`
- Người rà soát là agent Opus riêng, không biết kết luận của phiên điều phối.
- Vòng 1: 71/100, chặn → vòng 2: 84/100, chặn → vòng 3: **89/100, chặn vì một lỗi nhỏ**. Lỗi đó sửa ở `11e9a91`, sau khi chấm.
- Người rà soát ghi: sửa xong kèm test và cả bộ test qua thì không cần vòng rà soát đầy đủ thứ tư. Điểm không chấm lại.

| Vòng | Lỗi chặn | Cách xử lý |
|---|---|---|
| 1 | Dựng bản đồ bị sập khi tệp export kiểu `Object.freeze({ db })`; `lazy` làm mất cảnh báo "tệp được nạp nguyên khối" | Sửa ở `6d3702f` |
| 2 | Không thấy `import(/* @vite-ignore */ path)`; không thấy phương thức của dự án khi chữ ký TypeScript phức tạp | Đảo logic: chỉ liệt kê dạng vô hại, mọi dạng khác giữ cảnh báo (`1597159`) |
| 3 | Chú thích cuối dòng kết thúc bằng dấu chấm làm phương thức ngay dưới bị coi là lời gọi | Chỉ nhận dấu chấm trên cùng dòng (`11e9a91`) |

## Tester

- 3.179 test qua ở `11e9a91`; black, isort, flake8 sạch trong phạm vi CI.
- Không mất liên kết nào của `main`: người rà soát đo chín dự án thật ở vòng 3, phiên điều phối đo lại bảy dự án và sáu bộ ngẫu nhiên ở bản cuối.
- 1.200 dự án ngẫu nhiên của người rà soát: 8 ca im lặng khi còn thiếu nơi dùng, `main` 112.
- Đối chiếu trình biên dịch TypeScript trên sáu dự án thật: 757/776 chỗ truyền hàm đã nối, `main` 661.
- 17 app mẫu: đủ nơi dùng 61/129 (`main` 53), báo an toàn sai 0/129.
- Python 3.9.6 cho cùng bản đồ. Có bộ nhớ đệm và không có: giống nhau trên 372 dự án thử.

## CTO: 89/100 ở vòng 3 (A 21/25 · B 23/25 · C 22/25 · D 14/15 · E 9/10)

Trừ điểm vì lỗi chặn nêu trên, các dạng hiếm còn sót, và test chú thích chưa đủ.

## Designer: không áp dụng

Không đổi HTML hay D3.js của sản phẩm.

## Giới hạn đã biết

**Còn mất cảnh báo mà `main` có.** Người rà soát xếp mức nhẹ:

1. Phương thức của dự án trùng tên với phương thức chuẩn, viết theo kiểu hiếm: tên liệt kê trong chuỗi backtick, trường có decorator mà không gán giá trị, tên là một phần của chuỗi (`'prototype.map'`), phương thức `catch` ngay sau khối `try` có dấu ngoặc nhọn trong chuỗi, `Proxy`, tệp `.min.js`, thư mục bị cấu hình loại ra.
2. Trang do `lazy` nạp mà còn được nạp bằng: `import /* c */ (path)`, `import.defer(path)`, `import.meta.webpackContext`, `createRequire`, `vi.importActual(path)`, `new Function(...)`, đường dẫn chỉ có trong JSON, tệp `.coffee`, `.es6`, `.marko`.
3. Trang trong thư mục `pages/` mà `lazy` cũng nạp.

**Giống `main`:**

4. Hàm gán thẳng vào `exports` (`exports.list = async (req, res) => …`) chưa có trên bản đồ.
5. Một tệp vừa import thường vừa nạp thêm bằng `await import`: không có cảnh báo.
6. Phép chia hoặc dấu gạch chéo trong chữ của JSX có thể bị đọc nhầm thành biểu thức chính quy.

**Chưa rà soát lại:** bản sửa `11e9a91` (hai biểu thức tìm chữ, 8 ca test, ghi chú giới hạn). Phiên điều phối chạy lại script của người rà soát: các ca của lỗi chặn đều giữ cảnh báo, câu trả lời trên sáu dự án thật không đổi.

**Chưa thử:** Windows, máy chủ MCP, mở bản xuất HTML trong trình duyệt.
