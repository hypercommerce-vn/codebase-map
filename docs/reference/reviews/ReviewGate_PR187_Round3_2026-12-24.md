<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Review Gate: PR #187 Round 3 (vòng cuối)

- Ngày: 2026-12-24
- PR: https://github.com/hypercommerce-vn/codebase-map/pull/187, head `9a759e5`
- Reviewer: CTO, agent `reviewer` **mới** (Opus · high), đọc toàn bộ thay đổi, không được cho biết điểm hay lỗi của các vòng trước. Người của vòng 1 và 2 chỉ kiểm lại phát hiện của mình, không chấm điểm.

## Tester: PASS

| Check | Kết quả |
|---|---|
| Lint, `pytest`, CI | PASS · 1.441 test, 8 bỏ qua · CI 9/9 |
| CLI và bản đồ HTML | như vòng 1 |
| 951 dấu `` ` `` nằm trong template ở 183 tệp thật | khớp hết với TypeScript |
| npm, repo này, 17 app mẫu, một dự án React | không câu trả lời nào của `impact` đổi |

## CTO: 91/100, không chặn (A 23 · B 23 · C 23 · D 13 · E 9)

| # | Mức | Vấn đề | Trạng thái |
|---|---|---|---|
| N1 | nên sửa | Dấu `` ` `` trong chú thích khối nằm trong `${...}` làm lệch việc ghép cặp, chỗ dùng phía sau trên cùng dòng ra `none_found` sai. Hiếm | Đã sửa ở `a68343b`, có test |
| N2 | nên sửa, có thể để sau | Thời gian tăng bậc hai trên tệp nén một dòng. Có từ trước, nhưng nhánh này chạy nó trên cả tệp ngoài nguồn: tệp nhân tạo 300 KB mất 8,67 giây | Đã sửa ở `a68343b`, có test |
| N3 | nhỏ | Mất phương thức `run({ a, cb = function () {} },` khi tham số xuống dòng. `main` có phương thức nhưng sai dòng kết thúc. `impact` trả `unknown` | Để lại |
| N4 | nhỏ | `unknown` thừa khi chữ trong một template có template lồng trùng tên hàm: `` `could not save ${n} row${n > 1 ? `s` : ''}` `` | Để lại, có chủ ý: thừa `unknown` thì an toàn, thừa `none_found` thì không |
| N5 | nhỏ | Chú thích về số phiên bản cache sẽ lỗi thời | Đã bỏ ở `a68343b` |

Người rà soát đo riêng, so với TypeScript và `main`:

| Phép đo | `main` sai | Nhánh sai | Đúng ở `main`, sai ở nhánh |
|---|---|---|---|
| Biên template, 4.662 tệp thật | 119 | 0 | 0 |
| Hàm và dòng, 22.351 tệp sinh ngẫu nhiên | 3.926 | 46 | 1 |
| Bỏ sót chỗ dùng, cùng bộ trên | 5.704 | 63 | 0 |
| Bỏ sót chỗ dùng, 2.483 trang HTML | 605 | 1 | 1 |
| Phương thức giả, 11.395 lớp sinh ngẫu nhiên | 5.547 | 191 | 0 |

## Impact Analysis (`codebase-map diff origin/main`)

| Metric | Value |
|---|---|
| Changed Nodes | 96 (lệnh tính mọi hàm trong 5 tệp bị sửa, kể cả test) |
| Impact Zone | 13 |
| Risk Level | 🟡 Medium |

Nơi bị ảnh hưởng: `GraphBuilder`, `ImpactAnalyzer` và `HtmlParser`.

## Verdict

**91% ở vòng 3 → SHIPIT + NOTE** ⚠️

## Sửa sau vòng 3, chưa ai đọc lại (`a68343b`)

Đã hết số vòng cho phép, nên commit này chỉ có test và phép đo của người viết.

- 1.449 test qua, 8 bỏ qua; lint đạt.
- 20.686 tệp thật: mọi thứ parser ghi giống hệt bản người rà soát đã đọc. 21 dự án mẫu cũng vậy, kể cả câu trả lời của `impact`.
- Ca N1 và ba biến thể ra `unknown`; hàm không ai dùng vẫn ra `none_found`.
- Đánh dấu template trên tệp nén chậm nhất: 1,30 giây xuống 0,22 giây.

## Gộp `main` có PR #186 sau gate (`8b3d58a`)

PR #186 vào `main` (`7d5da6f`) sau vòng 3. Không phải sửa logic.

| Tệp | Cách giải |
|---|---|
| `BRIEF.md`, `project/board.html` | giữ phần của `main`, thêm các dòng của #187 |
| `codebase_map/graph/cache.py` | hai bên cùng đặt 1.10; nay là **1.11**, vì cache 1.10 của `main` chứa kết quả parser cũ |
| `codebase_map/graph/mentions.py` | git tự gộp; đã đọc lại: phần của #186 chỉ áp cho Python, phần của #187 chỉ áp cho script, không có tên trùng |

- 1.734 test qua, 13 bỏ qua, gồm test của #186; lint đạt.
- 271 ca của gate đều đúng. Trên `main` mới, 61 ca đúng.
- 21 dự án, 6.210 câu trả lời của `impact` so với `main` mới: không câu nào đổi, chỉ mất 3 phương thức giả ở npm.
- Cache do `main` mới ghi được dựng lại, không bị đọc nhầm.

## Còn sai như trên `main` (hiếm)

- Phép gán trong đối số: `save(a = b, function (err) {` vẫn bị nhận là phương thức.
- Regex đứng sau `}` của một khối trong `${...}`, và chữ JSX có dấu nháy hoặc `//` ở vài vị trí.
- `` const f = (x) => `...nhiều dòng...` `` bị ghi kết thúc ở dòng đầu. Cú pháp này thường gặp, nên cần việc riêng.
- `typescript_parser.py` đã hơn 1.800 dòng; nên tách `_CodeLines` ra tệp riêng ở PR sau.

## Chưa kiểm được

Thời gian và kết quả trên tệp `.vue`, `.svelte` (theo mã thì không đi qua đường mới). Bản đồ HTML chỉ mở bằng Chrome.

## Lượng dùng

Hai agent `reviewer` (Opus · high): người thứ nhất ba lượt (125.053, 191.756 và 214.357 token theo bộ đếm từng lượt), người thứ hai một lượt (171.121 token). Phần sửa và tầng Tester do phiên chính làm (Opus).
