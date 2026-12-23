<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Review Gate: PR #173 Round 1

- Ngày: 2026-12-23
- PR: https://github.com/hypercommerce-vn/codebase-map/pull/173 (`fix/map-zero-size-load` → `main`), head `ce4693e`
- Title: fix(exporter): keep the map usable when it loads with no canvas size
- PR class: **Bug fix có HTML** → Tester verify + CTO A+C+E + Designer C+D
- Reviewer: CTO (agent `reviewer`, Opus · high) và Designer (Sonnet · medium), độc lập, chạy song song

## Tester: PASS

| Check | Kết quả |
|---|---|
| Lint bản CI ghim (black 24.10.0, isort 5.13.2, flake8), `pytest` | PASS, 294 passed |
| Self-scan | 254 node / 1322 cạnh, không đổi |
| Tái hiện lỗi trên `main`: khung 0×0 lúc tải, rồi hiện ra | `scale(0)`, trống; Fit không cứu được |
| Cùng tình huống trên nhánh | 254/254 node |
| Sang Executive lúc đang tải, rồi quay lại | `main` 232/254, nhánh 254/254 |
| Thu cửa sổ còn 640×480, bấm Fit | `main` 156/254 lệch 150×116 px, nhánh 254/254 đúng tâm |

## CTO: 55/60 = 91,7% (A 20/25 · C 25/25 · E 10/10)

| # | Mức | Vấn đề |
|---|---|---|
| 1 | nên sửa | Khung mở dần bằng hiệu ứng: bản đồ canh ở kích thước khác 0 đầu tiên rồi kẹt (`scale(0.04)`); mở tức thì cũng lệch 139 px do sidebar có transition |
| 2 | nhỏ | Iframe khác origin `display:none`: canh khi đồ thị còn đang dàn, lệch nhẹ |
| 3 | nhỏ, có sẵn trên `main` | Rời Graph ở giây 3,5 rồi quay lại: minimap trống |
| 4 | nhỏ | Test bỏ qua âm thầm nếu thiếu `node`; chưa có test khung đổi cỡ liên tiếp |
| 5 | nhỏ | Mô tả PR chưa chính xác về `NaN` và lệch tâm |

## Designer: 40/40 (C 20/20 · D 20/20)

Không có lỗi do PR gây ra. Cũng nêu lỗi minimap trống (trùng CTO 3).

## Verdict

Final = 91,7 × 0,6 + 100 × 0,4 = **95,0%** → sửa 1, 3, 4, 5 (`2c513f7`), chấp nhận 2 (ghi trong mô tả PR), review vòng 2.
