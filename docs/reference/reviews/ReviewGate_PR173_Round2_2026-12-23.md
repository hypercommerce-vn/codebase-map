<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Review Gate: PR #173 Round 2

- Ngày: 2026-12-23 · head `2c513f7` · vòng trước 95,0%

## Tester: PASS

Lint PASS, 297 test PASS, CI 9/9. Khung mở dần: 254/254 node, lệch 0 px. Minimap sau khi rời Graph ở giây 3,5: 254 node.

## CTO: 58/60 = 96,7% (A 23/25 · C 25/25 · E 10/10)

| # | Mức | Vấn đề |
|---|---|---|
| A | nhỏ | Lần canh khung ở mốc 3 giây không qua bước chờ ổn định: khung mở đúng lúc đó (cửa sổ khoảng 0,3 giây) bị kẹt zoom |
| B | nên sửa | Test minimap vẫn qua khi xoá phần chặn; xoá `clearTimeout` cũng không test nào fail |
| C | nhỏ | Board và BRIEF chưa ghi phần sửa minimap |

Một trong 18 lượt đo minimap ra 0 node, CTO không tái hiện được. Tester lặp lại 8 lượt sau khi sửa: 8/8 đúng.

## Designer: 40/40

Minimap đã hết trống; mở bình thường giống bản cũ về zoom, vị trí và thời điểm hiện minimap; giữ mức zoom khi đổi tab, đổi cỡ.

## Verdict

Final = 96,7 × 0,6 + 100 × 0,4 = **98,0%** → sửa cả A, B, C, review vòng 3.
