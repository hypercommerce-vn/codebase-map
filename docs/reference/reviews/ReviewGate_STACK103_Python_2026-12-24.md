<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Review Gate: STACK-103, phần Python

- Ngày: 2026-12-24 · nhánh `feat/stack-103-values`
- Người rà soát là agent Opus riêng, không biết kết luận của phiên điều phối.
- Vòng 1 chặn → vòng 2: 75/100, chặn → vòng 3: 83/100, chặn → xác nhận phần sửa ở `f04aa6b`: **93/100, nên mở PR**

| Vòng | Mẫu tự viết | Lỗi chặn | Cách xử lý |
|---|---|---|---|
| 1 | 151 mẫu, 28 im lặng khi còn thiếu nơi dùng; bộ riêng 27 mẫu, 1 liên kết sai | 5 nhóm | Viết lại phần dò nơi đọc bảng |
| 2 | 216 mẫu, 57 im lặng | 8 nhóm | Bỏ hẳn phần dò; nơi đưa hàm đi luôn giữ cảnh báo |
| 3 | 215 mẫu, 192 đạt | 3 lỗi hẹp | Sửa điều kiện "dùng ngay tại chỗ" |
| Xác nhận | 215 mẫu cũ: 213 đạt · 55 mẫu mới: 45 đạt | Không | Khe `sort = order` sửa ở `60284b1` |

## Tester

- 1318 test qua ở `60284b1`; black, isort, flake8 sạch trong phạm vi CI.
- 12 gói Python thật: vòng 2 đọc 100 liên kết mới, vòng 3 đọc 75, không liên kết nào sai. Liên kết ở bản cuối giống hệt hai bản đó.
- Có bộ nhớ đệm và không có: kết quả giống nhau ở 56 bước sửa, thêm, đổi tên tệp.
- JS, TS, HTML: 17 app mẫu và `website` cho dữ liệu giống hệt `main`.

## CTO: 93/100 (A 23/25 · B 23/25 · C 24/25 · D 14/15 · E 9/10)

Trừ điểm vì khe `sort`, tệp phân tích dài, mô-đun trong thư mục ẩn, và CI chưa chạy lúc chấm.

## Designer: không áp dụng

Không đổi HTML hay D3.js của sản phẩm. Câu cảnh báo in ra của `impact` có đổi chữ.

## Giới hạn đã biết

1. CBM không tìm nơi đọc một bảng hàm. Với `TOOLS = {"a": save}`, nó chỉ dòng cất hàm và nói danh sách có thể thiếu.
2. Còn mất cảnh báo ở vài ca rất hiếm: `sort` của dự án nằm trong tệp bị loại trừ hoặc sinh bằng `__getattr__`; mô-đun của dự án trong thư mục ẩn.
3. Hàm con gọi thẳng `price(rows)` rồi được đưa đi: không có cảnh báo, giống `main`.
4. Tệp không phải UTF-8 không được phân tích, giống `main`.

**Sau khi gộp `main` có #178:** gỡ hai chỗ xung đột mã (số phiên bản bộ nhớ đệm, một điều kiện trong `graph/mentions.py`). 1564 test qua, các bộ mẫu và liên kết trên 12 gói giữ kết quả. Hàm và liên kết JS/TS giống hệt `main` trên 17 app mẫu, `website` và một dự án thật 3.356 hàm.

**Chưa rà soát lại:** bản sửa `60284b1` (một biểu thức tìm chữ và 5 ca test) và phần gỡ xung đột.

**Chưa thử:** Windows, dự án HC thật, mở bản xuất HTML trong trình duyệt.
