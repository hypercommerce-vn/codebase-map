<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Rà soát độc lập: `fix/impact-none-found-rest`

- Ngày: 2026-12-24 · PR: https://github.com/hypercommerce-vn/codebase-map/pull/188
- Người rà soát: agent `reviewer` (Opus · high), không được cho biết kết luận của tác giả
- Kết quả: `04fd55e` **81/100** → `9a0a4a4` **88/100** → `67c022b` **92/100**. Không lượt nào có lỗi chặn; cả ba đều "nên nhập".

| Mục | Lượt 1 | Lượt 2 | Lượt 3 |
|---|---|---|---|
| A Logic (25) | 20 | 22 | 23 |
| B Kiến trúc (25) | 21 | 23 | 23 |
| C Độ đúng (25) | 20 | 22 | 24 |
| D Chất lượng đầu ra (15) | 12 | 12 | 13 |
| E Sẵn sàng (10) | 8 | 9 | 9 |

Mục E trừ vì lúc chấm, board và BRIEF chưa cập nhật và chưa có CI.

## Lượt 1: đã sửa ở `cd31891`

| Phát hiện | Cách sửa |
|---|---|
| Hồi quy so với `main`: chữ `//` trong JSX ở `${...}` bị coi là chú thích | Chú thích trong `${...}` lại được tính như mã |
| 4.000 dòng `route(put, "/api/v1/*")` mất 6 giây | Bỏ mẫu tìm kiếm nhìn trước, đọc theo cặp ngoặc (`script_bindings.py`): 0,2 giây |
| Docstring đứng trước `...` bị coi là giá trị | Sửa quy tắc |
| Sót: danh sách props dài, chú thích sát tên, hàm mũi tên trong `if`, mặc định là chuỗi có ngoặc | Cùng `script_bindings.py` |
| Sót: `? :`, `[api.save]`, `later(save)`, `return save` trong chuỗi | Thêm dạng |

## Chạy chậm trên dòng dữ liệu dài: `9a0a4a4`

Lỗi có trong `main` từ #185. Lần đọc lại script chạy mẫu tìm mã ticket trên từng dòng; với dòng base64 có nhiều `//`, thời gian tăng theo bình phương độ dài. Lần đọc lại không dùng mã ticket nên nay bỏ bước đó.

| Trang có một dòng dữ liệu | `main` | Nhánh |
|---|---|---|
| 50.000 ký tự | 2,8 s | 0,04 s |
| 100.000 ký tự | 10,8 s | 0,06 s |
| 200.000 ký tự | 44,0 s | 0,09 s |

Người rà soát so câu trả lời của `ScriptText` tại 1.336.365 vị trí trong 321 tệp, trước và sau: giống hệt.

## Lượt 2: đã sửa ở `67c022b`

| Phát hiện | Cách sửa |
|---|---|
| Tham số có decorator không được nhận: `create(@Body() put: Dto)` | Lùi qua decorator |
| `export default function (put, b) {` bị bỏ qua | Xét cả câu `export` |
| `on ? run(put) : null}` rồi JSX, `: { a: 1 }`, mã không chấm phẩy: cảnh báo thừa | Đọc phần sau `run(put):` như một kiểu dữ liệu |
| Ngoặc lồng hàng nghìn tầng: thời gian tăng theo bình phương | Ghi nhớ kết quả từng ngoặc |

## Lượt 3
Không có ca nào xấu hơn `main` theo hướng `none_found` sai. Người rà soát sinh ngẫu nhiên 60.000 chữ ký TypeScript hợp lệ, bản này nhận đúng cả; cùng bộ đó `9a0a4a4` sai 9.761.

| Phát hiện (đều mức nhỏ) | Xử lý |
|---|---|
| Từ khoá đứng sau dấu chấm trong kiểu trả về: `typeof Role.enum` | Đã sửa ở `99ece5e`, một dòng kèm test, sau lượt này nên chưa có người khác đọc lại |
| Decorator dạng `@Body<Dto>() put`, `@(dec()) put` chưa nhận | Để lại, `main` cũng vậy |
| `x ? run(put) : y => 1` vẫn cho `unknown` thừa | Để lại: khó phân biệt với `run(put): kiểu => …` |

## Số đo ở mã cuối

| Phép đo | `main` | Nhánh |
|---|---|---|
| 4.844 ca dựng sẵn: `none_found` sai | 200 | 0 |
| Cùng bộ đó: `unknown` thừa | 454 | 310 |
| 12.000 ca ngẫu nhiên: `main` cảnh báo mà nhánh im lặng sai | – | 0 |
| 475 ca viết thêm cho lượt 2: đúng | 205 | 475 |
| 25 dự án có sẵn, 9.800 hàm: câu trả lời khác | – | 0 |

2.103 test qua, 13 bỏ qua; black, isort, flake8 sạch.

## Giới hạn đã biết

1. Câu chữ giống mã cho `unknown` thừa: `"Mode = save"`, `"Try the new app.save"`. Chỉ với tên mà nhiều hàm dùng chung.
2. Lỗi có sẵn ở parser, `main` cũng vậy, làm việc riêng: `c++ / 2` bị đọc thành biểu thức chính quy nên phần còn lại của dòng bị mất; chữ `//` trong JSX ngoài template; dòng dữ liệu dài trong tệp `.js` vẫn chậm ở lần đọc đầu.
3. Trong chuỗi, `"x + api.save"` vẫn `none_found`, giống `main`.

**Chưa kiểm:** Python 3.10 và Windows ở máy (CI chạy 3.10 đến 3.12 trên Linux); dự án NestJS, Angular hay React lớn có import đổi tên trùng hàm khác.
