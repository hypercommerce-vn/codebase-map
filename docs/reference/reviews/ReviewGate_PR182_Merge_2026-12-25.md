<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Rà soát: PR #182 (gồm cả #180) sau khi gộp `main`

- Ngày: 2026-12-25 · PR: https://github.com/hypercommerce-vn/codebase-map/pull/182
- Người rà soát: agent `reviewer` (Opus · high), không được cho biết kết luận của phiên điều phối. Vòng 1 và 2 một người, vòng 3 người mới, vòng 4 người mới nữa.
- Kết quả: 77 → 78 → 82 (đều chặn) → **89/100, đạt, không còn lỗi chặn** → xác nhận phần sửa sau đó: 88 → **90/100, nên nhập** (`36ef981`)

Dự án quy định tối đa ba vòng. Vòng 4 chạy vì CEO chọn "Sửa và rà thêm" ngày 25/12.

## Bốn vòng

| Vòng | Điểm | Lỗi chặn | Cách xử lý |
|---|---|---|---|
| 1 | 77 | `features` giữ "verified" khi hàm đã đổi, vì PR bỏ cạnh cũ mà không có cạnh thay | Chỉ bỏ cạnh khi chắc là gói ngoài |
| 2 | 78 | Còn ba đường khác dẫn tới cùng lỗi | Đổi hướng: PR **chỉ thêm cạnh**, giữ mọi cạnh của `main`. Xoá phần đoán gói ngoài |
| 3 | 82 | Lời gọi đã nối ở hàm ngoài che lời gọi chưa nối ở hàm lồng bên trong, `impact` nói danh sách đủ | Cạnh chỉ tính cho hàm trong cùng chứa dòng đó |
| 4 | **89** | Không | Sửa thêm một lỗi nhỏ của bản sửa vòng 3 (`fbce7da`) |

Lỗi vòng 3 rộng hơn lúc báo: bộ thử 24 kiểu lồng nhau cho thấy 17 kiểu sai. `main` cũng sai 17 kiểu đó khi đối tượng nằm cùng tệp; nay cả hai trường hợp đều hết.

## Số đo ở bản gộp cuối

| Phép đo | `main` | PR |
|---|---|---|
| Lời gọi qua import nối được, hai dự án thật | 0/165 | 165/165 |
| Như trên, hai dự án ghép đối tượng bằng `{ ...a, ...b }` | 0/105 | 0/105 |
| Cạnh cũ bị mất, chín dự án thật | – | 0 |
| 2.700 dự án ngẫu nhiên: nói "đủ" mà trình biên dịch biết nơi dùng khác | 25 | 2, cả hai có sẵn ở `main` |
| Kiểu hàm lồng nhau nói "đủ" sai (24 kiểu × 2 cách) | 17 | 0 |
| Hàm chuyển thành "none found" trên dự án thật | – | 0 |

- 2.609 test qua; black 24.10.0, isort 5.13.2, flake8 sạch. Python 3.9.6 cho kết quả giống ở bộ thử hàm lồng nhau.
- Người rà soát chạy riêng ở vòng 4: 2.100 dự án JS ngẫu nhiên so với lời gọi thật lúc chạy bằng Node, 2.400 trang HTML, 450 dự án có và không có bộ nhớ đệm, 16.576 trạng thái bằng chứng. Không mất cạnh, không có "none found" mới, không có câu "đủ" sai mà `main` không có.
- 200 trên 202 cạnh mới ở dự án thật được trình biên dịch TypeScript xác nhận, hai cạnh còn lại đọc tay và đúng.

## Điểm vòng 4: 89/100 (A 23/25 · B 25/25 · C 20/25 · D 13/15 · E 8/10)

Trừ điểm vì bảy chỗ phá thử test chưa bắt (đã thêm test cho phần đổi câu trả lời), nhiều biểu thức tìm chữ đan nhau, README thiếu một giới hạn (đã thêm), và một commit cũ tên "wip:".

## Sau vòng 4

| Commit | Nội dung |
|---|---|
| `fbce7da` | Tệp có `export *` chỉ tính tên được khai báo là export của mình, không tính tên trong phần giá trị. Khớp trình biên dịch ở 747/747 câu |
| `f900aeb` | Gộp `main` có #188. Giữ cả hai bên ở hai tệp; người rà soát thử 9 dự án mẫu, cảnh báo nào mất đi đều đúng |
| `509eda2` | Hết chậm khi tệp rất dài: template 12.000 dòng 93 → 0,2 giây; 2.000 hàm trên một dòng 47 → 0,1 giây. Câu trả lời không đổi |
| `36ef981` | Sửa lỗi có sẵn trên `main` từ #188: dựng bản đồ dừng trên Python 3.9 khi tệp JS/TS có `${...}` |

Người rà soát vòng 4 đọc lại cả bốn commit:

- `f900aeb`: 88/100, đạt; một lỗi mức vừa là chỗ chậm do `fbce7da` gây ra, sửa ở `509eda2`.
- `36ef981`: **90/100**, đạt, không có phát hiện mới. So với `f900aeb`: câu trả lời giống hệt trên 600 dự án JS, 300 trang, 60 dự án có template và 5 dự án thật. Python 3.9.6 và 3.14 cho kết quả giống nhau ở 60 dự án.

## Designer: không áp dụng

Không đổi HTML hay D3.js của sản phẩm.

## Giới hạn đã biết

1. Hàm mà đối tượng lấy từ `...đối tượng khác` chưa nối. Đây là phần hụt lớn nhất trên mã thật. `impact` vẫn trả "chưa biết" kèm dòng.
2. Tệp gọi có hàm riêng cùng tên thì lời gọi thường nối vào cả hai, giống `main`. Có chủ ý.
3. `export *` đứng trước `export { x } from` cùng tên: có thể nối nhầm sang tệp đứng trước, giống `main`.
4. `window.App?.save()` trong trang nối vào `const App`, dù lúc chạy `window.App` không tồn tại. Hiếm.
5. Dựng bản đồ chậm hơn khoảng 5–10%, một dự án nhỏ 20% (1,2 → 1,4 giây).
6. Tệp có `export *`: lệnh `export` thứ hai trên cùng một dòng, hoặc tên có dấu, không được tính là export của tệp.
7. `typescript_parser.py` dài hơn 2.200 dòng, nên tách ở một PR riêng.

**Chưa thử:** Windows, tệp `.vue` và `.svelte`, mở bản xuất HTML trong trình duyệt.
