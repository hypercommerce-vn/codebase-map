<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Rà soát thêm: PR #185 sau khi gộp #178, #186, #187

- Ngày: 2026-12-24 · PR: https://github.com/hypercommerce-vn/codebase-map/pull/185
- Người rà soát: agent `reviewer` mới (Opus · high), tự kết luận trước khi đọc báo cáo vòng 3
- Kết quả: `f812cb4` **80/100, chặn** → `53133e7` **92/100, nên nhập**

## Vì sao cần

Ba vòng `/review-gate` dừng ở 77/100 và commit sửa sau đó chưa ai đọc lại. Khi gộp `main`, `script_text.py` lại lệch với bộ phân tích mà #178 vừa đổi: 18/36 ca đối chiếu sai, trong khi 1779/1780 test vẫn qua.

## Đã sửa

| Commit | Nội dung |
|---|---|
| `cf54c58` | `script_text.py` không chép quy tắc nữa. Nó cho chính bộ phân tích đọc lại tệp và ghi chỗ đã tìm lời gọi |
| `53133e7` | Xoá phần đoán "kiểu hay giá trị". Lỗi chặn nằm ở đây: `(n): Fn => n>3 ? save : 0` hay `<Icon />{save}` bị coi là kiểu, `impact` trả `none_found` ở chỗ `main` vẫn cảnh báo |

Xoá thay vì vá, vì trên bốn dự án thật (17.640 hàm) phần đoán chỉ bớt được một chỗ cảnh báo.

## Số đo ở `53133e7`

| Phép đo | `main` | PR |
|---|---|---|
| 6.306 dự án mẫu: `main` cảnh báo mà PR im lặng | – | 0 |
| Bộ 5.020 dự án: im lặng sai | 3.408 | 0 |
| Bộ 1.205 dự án: im lặng | 747 | 65 (23 ca đúng, 42 ca là giới hạn 1) |
| 183 dự án mẫu viết thêm: im lặng sai | – | 0 |
| Bốn dự án thật: số chỗ cảnh báo | 125.028 | 125.128, không hàm nào mất cảnh báo |
| Hàm và cạnh trên 17 app mẫu và `website` | – | giống hệt |

- 2013 test qua; black, isort, flake8 sạch. Có và không có bộ nhớ đệm: giống nhau trên 80 dự án.
- Phá thử 13 chỗ trong phần sửa cuối, test bắt 12; chỗ còn lại gần như thừa.

## Điểm CTO: 92/100 (A 24/25 · B 24/25 · C 23/25 · D 13/15 · E 8/10)

Mục E trừ vì lúc chấm board, BRIEF chưa cập nhật và chưa có CI.

## Giới hạn đã biết

1. Import đổi tên có chú thích xen giữa (`save /* a */ as /* b */ put`) hoặc tên trong nháy (`"save" as put`): vẫn `none_found`, giống `main`.
2. Lời gọi sau ` // ` trong chữ JSX: vẫn `none_found`, giống `main`.
3. Lớp trùng tên chỉ dùng làm kiểu ở dòng khai báo hàm nay bị tính là nơi dùng. Có chủ ý.
4. Dựng chậm hơn trên dự án nhiều tên trùng: 5,2 → 6,2 giây ở một dự án 3.455 hàm (đo ở `f812cb4`). Dự án ít tên trùng không đổi.

**Chưa đo:** dự án NestJS hay React lớn, nơi giới hạn 3 có thể gặp nhiều hơn.
