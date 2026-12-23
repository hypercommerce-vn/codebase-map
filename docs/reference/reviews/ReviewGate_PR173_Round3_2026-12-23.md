<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Review Gate: PR #173 Round 3 (vòng cuối)

- Ngày: 2026-12-23 · head `82bea03` (sửa lỗi vòng 2 ở `226346f`) · 95,0% → 98,0% → 99,0%

## Tester: PASS

Lint PASS, 298 test PASS, CI 9/9 trên `82bea03`. Khung bắt đầu mở ở giây 2,92: 254/254 node, lệch 1–2 px.

## CTO: 59/60 = 98,3% (A 24/25 · C 25/25 · E 10/10)

- A, B, C của vòng 2 đã sửa. Khung mở ở 8 mốc từ 2,70 đến 3,30 giây: đủ 254/254 node, lệch tối đa 3 px. Phá code 10 kiểu thì 9 kiểu có test fail; kiểu còn lại chỉ gây vẽ thừa.
- Mở bình thường: bản đồ canh khung trễ thêm khoảng 0,3 giây, zoom và vị trí gần như trùng bản cũ.
- Trừ 1 điểm: iframe khác origin bị `display:none` thì lệch khoảng 22 px, vẫn đủ node.

## Designer: 40/40 (điểm vòng 2)

Không chấm lại vòng 3: thay đổi duy nhất người xem thấy là 0,3 giây chờ ở lần canh khung đầu tiên.

## Verdict

Final = 98,3 × 0,6 + 100 × 0,4 = **99,0%** → ✅ **SHIPIT + NOTE**, chuyển CEO.

**NOTE:** chưa thử Firefox, Safari, toàn màn hình thật và file PNG xuất ra. Ở vòng 2 có một lượt đo minimap ra 0 node, chưa rõ nguyên nhân; 12 lượt đo lại sau đó đều đúng.
