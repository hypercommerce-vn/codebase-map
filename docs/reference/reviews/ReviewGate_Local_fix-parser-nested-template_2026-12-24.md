<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Review Gate (Local): `fix/parser-nested-template`, PR #187

- Ngày: 2026-12-24 · ba vòng rà soát độc lập trước khi mở PR · 71% → 83% → **87%**
- Phạm vi: `codebase_map/parsers/typescript_parser.py`, `codebase_map/graph/cache.py` và test. Không đổi HTML hay D3.js nên không có tầng Designer.
- `/review-gate PR #187` (Mode 2) đã chạy sau đó, trên bản gộp với `main` có PR #178: `ReviewGate_PR187_Round{1,2,3}_2026-12-24.md`.

## Hai lỗi được sửa

1. Template literal nằm trong `${...}` của template khác bị coi là chỗ kết thúc template ngoài. Khi bên trong có `//`, dấu nháy hay ngoặc nhọn, các hàm phía dưới mất hoặc bị gán nhầm.
2. `save(row, function (err) {` trong thân phương thức bị nhận là khai báo phương thức `save`, nên mất lời gọi.

Cả hai làm `codebase-map impact` có thể trả `none_found` sai.

## Ba vòng rà soát (tầng CTO)

| Vòng | Commit | Điểm | Chiều C | Phát hiện chính | Trạng thái |
|---|---|---|---|---|---|
| 1 | `a2df099` | 71/100, chặn | 14/25 | Đoán nhầm regex với phép chia trong `${...}`, mất mọi hàm phía dưới · mất phương thức trả về hàm `run(cb): (() => void) {` · chậm bậc hai trên dòng dài | Đã sửa ở `3c4385f`, có test |
| 2 | `3c4385f` | 83/100, chặn | 19/25 | Mất phương thức `createBooking(@Body() {` xuống dòng · `//` trong chữ JSX nuốt dấu đóng template | Đã sửa ở `95aed77`, có test |
| 3 | `95aed77` | **87/100**, không chặn | 22/25 | Chú thích có `</li>` bị coi là chữ JSX · mất `run({ onDone = function () {` xuống dòng | Đã sửa ở `eb3fd7d`, có test |

**Chưa ai đọc lại commit `eb3fd7d`.** Người viết đã chạy lại mọi ca của vòng 1 và vòng 3 trên commit này: không ca nào `main` đúng mà nhánh sai.

## Đã kiểm trên `eb3fd7d`

- 1.106 test qua, 8 bỏ qua. 30 test mới rớt trên `main`. Lint đạt bản CI ghim (black 24.10.0, isort 5.13.2, flake8).
- 20.686 tệp JS/TS so với trình biên dịch TypeScript: 27 tệp đổi so với `main`. Bỏ 129 hàm giả, thêm 4 hàm thật, sửa 8 dòng kết thúc, không mất hàm thật nào.
- 14.162 regex và phép chia lấy từ mã thật, đặt vào `${...}` cùng nội dung hiểm: không đọc lệch chỗ nào.
- 1.308 đoạn chữ JSX, làm như trên: 127 đoạn đọc lệch, đường lùi đọc lại theo cách cũ nên không mất hàm.
- Khoảng 16.000 chữ ký và lời gọi ngắt dòng ở mọi vị trí: không ca nào kém `main`; lời gọi bị nhận nhầm là phương thức 2.772 → 176.
- Repo này và 17 app mẫu: đồ thị không đổi, `tests/stacks/baseline.json` giữ nguyên. npm: bỏ 3 phương thức giả, không câu trả lời nào của `impact` đổi.

## Còn sai như trên `main` (hiếm)

- `foo(b) : bar(c, function (e) {` khi dòng trước kết thúc bằng `?`, và `save(cb = function () {`.
- Trong `${...}`: regex đứng sau `}` hoặc `<`, và chuỗi nối dòng bằng dấu gạch chéo ngược.
- Regex có dấu nháy ngược sau `=>` ở ngoài template. PR #178 đã sửa lỗi này và đã vào `main`.

## Impact Analysis

`codebase-map diff origin/main`: 57 hàm và lớp nằm trong ba tệp bị sửa, phần lớn vì lệnh này tính cả tệp.

## Verdict

⚠️ **NOTE** (Mode 1, 80 đến 89 điểm: được đẩy lên kèm ghi chú). Cần chạy `/review-gate PR #187` trước khi CEO duyệt.
