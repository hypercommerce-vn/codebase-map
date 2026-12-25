# BRIEF.md — Codebase Map Session Brief
> **Đọc file này ĐẦU TIÊN mỗi session. Cập nhật cuối mỗi session.**
> Version: 6.13 | Cập nhật: 25/12/2026 (PR #189 STACK-103 phần JS/TS: nhận hàm tạo qua lớp bọc, màn hình tải chậm và hàm truyền như giá trị, chờ CEO duyệt · PR #182 nối lời gọi qua đối tượng giữa các tệp TS/JS, CEO duyệt và nhập 25/12 `3d8f248`; PR #180 đóng vì `main` đã có đủ · PR #185 `impact` hết nói sai khi tên nằm trong chuỗi hoặc import đổi tên, CEO duyệt và nhập 24/12 `0935440` · PR #188 sửa bốn mẫu còn sót của việc đó và chỗ dựng chậm trên trang nhúng dữ liệu, đã nhập 25/12 `2d7829f` · PR #176 đọc hàm JavaScript trong tệp .html và PR #183 `impact` ba trạng thái, đã merge · PR #178 nhận thêm ba kiểu khai báo hàm JS/TS, merged `1bff0e1` · PR #186 nối hàm Python truyền như giá trị, CEO duyệt và nhập 24/12 · PR #187 parser hết mất hàm sau template lồng, review gate 84% → 92% → 91%, CEO duyệt và nhập 24/12 · CBM-STACK: CEO duyệt kế hoạch 10 combo vibecoding, đang làm đợt 1 · PR #173 sửa bản đồ trống khi tải lúc ẩn, merged · CBM-WEB website v0.1 CEO duyệt deploy 02/12, chờ tên miền + VPS · trước đó 22/04: INITIATIVE SEALED · S1+S2+S3 COMPLETE · 3 PyPI · 3 plugins)

---

## 🎯 TRẠNG THÁI HIỆN TẠI

**Codebase Map v2.2 — Production ready — Public OSS**

Tất cả sprints COMPLETE (85 SP, 582 tests):
- v1.0 — Core graph generator ✅
- v1.1 — CM-S1 UX polish (15 SP) ✅
- v1.2 — CM-S2 Workflow tool (18 SP) ✅
- v2.0 — CM-S3 Multi-view + TypeScript (22 SP) ✅
- v2.0.1 — Hotfix (3 SP) ✅
- v2.1 — CBM-P1 Metadata + Snapshots (7 SP) ✅
- v2.2 — CBM-P2 Dual-Snapshot Diff Engine (12 SP) ✅

**Repo split 16/04/2026:** KMP (Knowledge AI Platform) tách sang repo riêng (private):
- KMP repo: https://github.com/hypercommerce-vn/knowledge-AI-platform
- CBM repo (this): standalone public OSS — free unlimited CI on GitHub Actions

---

## 🧭 CBM-STACK — 10 combo vibecoding (✅ CEO duyệt 23/12/2026 · đang làm đợt 1)

- Đề xuất: `docs/active/cbm-top-stacks/De_Xuat_Top10_Combo_2026-12.md`. Số liệu và script đo: `docs/active/cbm-top-stacks/do-luong/`.
- Top 10: Vite React · Next.js · TanStack Start · HTML/JS thuần · Python script · Node/TS · Desktop (Electron/Tauri) · Expo · React + FastAPI · Python web.
- Số đo xuất phát trên 14 app mẫu (trước → sau PR #151): báo an toàn sai 89/97 → 58/97; nối đúng lời gọi giữa hai hàm 6/79 → 40/79; đúng địa chỉ API 0/21 ở cả hai. Số ghi trước đó (61/69 → 31/69) tính bằng đáp án thiếu, đã đính chính.
- STACK-101 (bộ đo 17 app mẫu trong CI): PR #177, merged 23/12 (`02c9341`). STACK-102 (`impact` trả thêm câu "chưa biết"): PR #183, merged 24/12 (`8622d0f`). STACK-103 phần Python (nối hàm truyền như giá trị): PR #186, rà soát độc lập 3 vòng, 93/100, CEO duyệt và nhập 24/12; `docs/reference/reviews/ReviewGate_STACK103_Python_2026-12-24.md`. CBM không tìm nơi đọc bảng hàm: chỉ dòng cất hàm và cảnh báo danh sách có thể thiếu. Phần JS/TS của STACK-103: PR #189, ⏳ chờ CEO duyệt, xem mục CBM-VALUES-JS bên dưới. STACK-104: PR #176 (merged 24/12, `e2245af`) đã làm phần đọc `<script>` trong tệp HTML.
- Sửa tiếp STACK-102, **PR #185** (✅ CEO duyệt và nhập 24/12, `0935440`): `impact` nói "none found" sai cho hàm trong tệp `.js`/`.ts` khi tệp dùng nó có hàm trùng tên, và chỗ dùng nằm trong chuỗi (`onclick="api.save()"`) hoặc qua tên import đổi (`save as put`). Nay trả "chưa biết" và chỉ ra dòng; chuỗi Python áp cùng quy tắc. Nhiễu: repo này thêm 3 chỗ trên 6.425, 17 app mẫu không đổi, `baseline.json` giữ nguyên. `/review-gate` đủ 3 vòng, **chưa đạt mốc 90%**: 87 → 86 → **77/100** (báo cáo: `docs/reference/reviews/ReviewGate_PR185_Round{1,2,3}_2026-12-24.md`). Rà soát thêm sau khi gộp #178, #186, #187: 80 → **92/100**, không còn lỗi chặn (`ReviewGate_PR185_Extra_2026-12-24.md`); 2.013 test qua. `parsers/script_text.py` nay hỏi thẳng bộ phân tích thay vì chép quy tắc, và không còn đoán tên nào là kiểu dữ liệu. Phần còn sót lúc đó đã sửa ở PR #188.
- Sửa tiếp STACK-102, **PR #188** (✅ đã nhập 25/12, `2d7829f`): bốn kiểu mã còn làm `impact` nói "none found" sai, gồm template lồng, chuỗi ba nháy của Python dùng làm giá trị, mã trong chuỗi không kèm `(` (`"return api.save"`), và biến trùng tên với hàm import đổi tên. Bộ 4.844 ca dựng sẵn: im lặng sai 200 → 0. Trên 25 dự án có sẵn ở máy (9.800 hàm), không câu trả lời nào đổi. Kèm bản sửa chạy chậm do #185 gây ra: trang HTML có một dòng dữ liệu 100.000 ký tự, dựng bản đồ 9,0 → 0,1 giây. Rà soát độc lập 3 lượt: 81 → 88 → **92/100**, không có lỗi chặn (`docs/reference/reviews/ReviewGate_Local_fix-impact-none-found-rest_2026-12-24.md`); 2.103 test qua. Còn sót, đều ở parser và có từ trước: `c++ / 2` làm lệch phần còn lại của dòng; chữ `//` trong JSX; dòng dữ liệu dài trong tệp `.js` vẫn chậm.
- Ngoài kế hoạch, cùng nguyên tắc đợt 1: bot "Codebase Map — PR Impact" không còn ghi "Low" khi chưa chắc (PR #184, `/review-gate` 3 vòng: 72% → 83% → **95%, SHIPIT + NOTE**, merged 24/12, `28bdaec`). Bot so bản đồ của bản gốc với bản PR, đếm hàm thêm, sửa, xoá cộng mọi thứ phụ thuộc trong 3 bước (dưới 10 Low, 10 đến 50 Medium, trên 50 High), và ghi "Unknown" kèm lý do khi thiếu bản đồ, không đọc tệp nào hoặc có thể đếm sót. Mã: `scripts/pr_impact_comment.py`, test: `tests/codebase_map/test_pr_impact_comment.py`.
- Ngoài kế hoạch, cùng nguyên tắc đợt 1, **PR #187** (✅ đã qua `/review-gate`, CEO duyệt và nhập 24/12): parser JavaScript/TypeScript hết mất hàm nằm sau một template lồng, hết nhận nhầm `save(row, function (err) {` là phương thức, và `impact` thấy được chỗ dùng nằm sau template lồng. Cả ba từng làm `impact` nói "none found" sai. Đã gộp `main` có #178 và #186. Review gate 3 vòng: 84% (bị chặn: lúc gộp, hai hằng trùng tên làm hỏng một phần của #178) → 92% → **91%**, SHIPIT + NOTE, không còn lỗi chặn. Hai lỗi vòng 3 nêu đã sửa ở `a68343b`, **chưa có người khác đọc lại**. So 20.686 tệp với TypeScript: 30 tệp khác `main`, đều là cải thiện. Bản gộp với #186 (`8b3d58a`, không sửa logic): 1.734 test qua, câu trả lời trên 17 app mẫu không đổi so với `main`. Báo cáo: `docs/reference/reviews/ReviewGate_PR187_Round{1,2,3}_2026-12-24.md`.
- Kế hoạch 31 SP, 14 PR, ba đợt: không báo an toàn sai → nối web TypeScript + Supabase → Python web + desktop. Đợt 2 cần design duyệt trước.
- CEO đã duyệt: 10 combo và thứ tự ba đợt · thay CBM-LANG-P1, bỏ Java · dừng sau đợt 2 chờ 5 người dùng thử. PR #151 (CBM-VIBE tầng 1, gồm #145–#150 trừ #148) đã nhập `main` ngày 23/12 (`a065193`). Phần board/BRIEF của tầng 1 còn ở PR #166, đang xung đột.

---

## 🌐 CBM-WEB — Website dự án v0.1 (✅ design 15/11 · PR #152 merged 16/11/2026 · chờ deploy)

- Thư mục `website/`, nhánh `feat/cbm-website`. Landing tĩnh song ngữ (`/` VI, `/en/` EN) + demo thật `/demo/`.
- `python website/build.py` dựng đồ thị từ `codebase_map/` của repo → demo, số liệu (200 node · 165 liên kết trên bản đồ · 992 lời gọi/import) và output terminal đều là kết quả thật.
- Deploy: `website/deploy/deploy.sh` (nginx + certbot trên VPS) hoặc `website/docker-compose.yml`. Hướng dẫn: `website/README.md`.
- Đã verify: desktop/mobile, sáng/tối, link 200, Docker nginx (CSP, gzip, 404, redirect). **Chưa deploy lên VPS thật.**
- ✅ CEO duyệt v0.1 làm design (15/11/2026), giữ khối "Sắp tới" (hướng CBM-VIBE) như trong bản đã duyệt.
- **PR #152** (`feat/cbm-website`): review gate 3 vòng 85.2% → 93.0% → **94.4% SHIPIT+NOTE** (CTO 96.7% · Designer 91), CI 9/9 PASS (thêm job `website`: lint + build + kiểm placeholder + `bash -n deploy.sh`). Báo cáo: `docs/reference/reviews/ReviewGate_PR152_Round{1,2,3}_2026-11-15.md`.
- Review chặn được: `deploy.sh` có thể xoá file ngoài web root (thư mục lạ, symlink, `//`), chạy lại `--setup` mất HTTPS certbot, câu quảng cáo về quyền riêng tư nói quá, terminal che hình ở tablet, tương phản dưới chuẩn AA. `--setup` đã test 9 kịch bản trong container.
- ✅ 16/11/2026: CEO duyệt, PR #152 merged vào `main` (merge commit `e7a9b91`).
- Còn chờ: tên miền + VPS (IP, user SSH) để chạy `deploy.sh --setup` rồi certbot.
- Ticket riêng (exporter/parser) → **PR #155** (✅ CEO duyệt, merged 02/12/2026, `e31cf33`; kiểm lại trên `main` sau VIBE-106: lint + 289 tests PASS):
  - ✅ Đã sửa: badge "v2.0" viết cứng (nay lấy `codebase_map.__version__`); "1 domains" → "1 domain", và mọi nhãn đếm khác trên trang (kết quả tìm kiếm, panel node, Executive, API Catalog) dùng chung helper `plural()`; dòng Flows trống (CSS `display:flex` đè thuộc tính `hidden`). Graph không đổi.
  - ⏳ Chờ CEO, chưa code: toolbar/minimap che legend và panel node (toolbar che legend là lỗ hổng của design v2; minimap che panel là do exporter lệch design; cần duyệt design trước), và `_detect_domain` chỉ biết domain HC (đề xuất lấy package cấp 1 làm domain). Đề xuất: `docs/active/map-demo-fixes/Proposal_Map_Layout_and_Package_Domains.md`.
  - ✅ **PR #173** (review gate 99,0% SHIPIT+NOTE, merged 23/12/2026, `1220e86`): bản đồ trống (NaN) khi tải lúc khung có kích thước 0; không canh khung khi chuyển tab lúc đang tải; minimap trống nếu rời Graph khoảng giây 3,5; Fit lệch sau khi đổi cỡ cửa sổ.
  - Chưa xử lý: màu xanh lá mang hai nghĩa (service ở hero, method ở demo).
- Phát hiện: `_FLOW_PATTERN` trong `python_parser.py` khớp mọi comment có chữ `flow:` → demo hiện flow giả "name1, name2". ✅ Đã sửa ở PR #148 (merge 15/11); nhánh website đã merge main, demo hết flow giả.

---

## 📄 CBM-HTML — Đọc hàm JavaScript trong tệp `.html` (✅ PR #176, merged 24/12/2026, `e2245af`)

- `generate` trên một công cụ chỉ có `index.html` trước đây ra 0 node. Nay mỗi thẻ `<script>` có JavaScript (kể cả `type="module"`) đi qua bộ phân tích JS sẵn có, giữ đúng số dòng của tệp HTML. Khai nguồn với `language: html`; nguồn `typescript`/`javascript` không đọc `.html`, nên dự án sẵn có giữ nguyên kết quả.
- Bỏ qua: thẻ có `src`, thẻ JSON, script trong chú thích HTML, hàm của thư viện nén dán vào trang (có in cảnh báo), và bản đồ do chính Codebase Map xuất ra. Code của trang nằm cạnh thư viện vẫn giữ đủ.
- Không có tệp cấu hình: thư mục chỉ có trang HTML được nhận tự động; thư mục có mã Python/TS thì `generate` in sẵn nội dung `codebase-map.json` để thêm trang vào bản đồ.
- Mã: `codebase_map/parsers/html_parser.py` (mới), vài dòng trong `graph/builder.py`, `config.py`, `cli.py`. và `graph/mentions.py`. `typescript_parser.py` không sửa. 934 test qua, lint đạt bản CI ghim.
- `/review-gate` 3 vòng: 84% → 85% → **90%, SHIPIT + NOTE** (báo cáo: `docs/reference/reviews/ReviewGate_PR176_Round{1,2,3}_2026-12-24.md`). Hai lỗi chặn đã sửa, có test: dòng viết gọn bị nhầm là mã nén, và chú thích kết thúc bằng dấu chấm làm mất lời gọi ở dòng kế tiếp. 
- Rà soát thêm theo yêu cầu CEO, sau khi gộp PR #183 (`impact` ba trạng thái): 88/100 có một lỗi chặn → **94/100, không còn lỗi chặn** (báo cáo: `docs/reference/reviews/ReviewGate_PR176_Extra_2026-12-24.md`). Lỗi chặn: `impact` có thể nói "none found" cho hàm mà trang HTML có dùng, khi trang có hàm trùng tên. Nay mã trong `<script>` được dò theo đúng quy tắc của tệp `.js`. Năm mẫu hẹp của lượt sau đã sửa, chưa có người khác đọc lại.
- Chưa làm: `codebase-map diff <ref>` chỉ xét tệp `.py` (`graph/diff.py`) nên chưa báo thay đổi của `.html` lẫn `.ts`; dùng `snapshot-diff`. Hàm viết kiểu `const f = function () {}`, `window.f = function () {}` và phương thức trong object: xem CBM-JSFN ngay dưới. Lời gọi trong thuộc tính HTML (`onclick="save()"`) chưa thành cạnh, nhưng `impact` liệt kê là chỗ chưa nối được. Tệp `.js`: `impact` còn bỏ sót lời gọi trong chuỗi và hàm import đổi tên rồi truyền đi, khi có hàm trùng tên (có từ #183).

---

## 🔎 CBM-JSFN — Nhận thêm ba kiểu khai báo hàm JS/TS (✅ PR #178, đã merge 24/12, `1bff0e1`)

- Bộ phân tích TS/JS nay nhận `const f = function () {}` (kể cả `async`, `function*`), `window.f = function () {}` / `() => {}`, và phương thức trong `const App = { init() {}, save: function () {}, load: () => {} }`. Dùng được cho cả tệp `.ts`/`.js` lẫn trang `.html`.
- Id phương thức là `module.App.init`, không trùng hàm `init` cấp cao nhất. `App.save()` và `this.save()` nối đúng phương thức khi object nằm cùng tệp, hoặc cùng trang HTML.
- Không thành node: callback ẩn danh, thuộc tính cấu hình, kết quả của lời gọi hàm.
- `impact` với các hàm này: chỗ khai báo không bị tính là nơi dùng. Trả lời "chưa biết" khi hàm gắn trên `window`, hoặc khi object chứa nó được export, truyền đi hay đọc theo tên tính lúc chạy, vì lúc đó hàm có thể được gọi mà không nhắc tên.
- Dự án TS sẵn có có thể có thêm node. Trên bộ mẫu trong `tests/` (111 tệp): 174 → 176 node, 659 → 664 cạnh, không mất node hay cạnh nào. Hai node mới là form action của SvelteKit; `tests/stacks/baseline.json` đã ghi mức tăng (nhận 106 → 108/152 hàm, tra tên lệch 1 → 0, báo an toàn sai vẫn 0/129).
- Mã: `parsers/function_values.py` (mới), `parsers/typescript_parser.py`, `parsers/html_parser.py`, `fingerprint.py`, `graph/mentions.py`, `graph/impact.py`, `graph/builder.py`, `features.py` (sửa phương thức vẫn làm hết hạn bằng chứng của tính năng ở tệp khác), `exporters/html_exporter.py` (thanh bên liệt kê phương thức của object, giao diện giữ nguyên), cache 1.4.
- Hai hàm trùng tên trong một tệp: bản đồ giữ hàm mà `main` đã nhận, hoặc hàm nằm ngoài nhất, và `impact` nói rõ còn một hàm khác.
- `/review-gate` 3 vòng: 84,6% (bị chặn) → 92,2% → **91,4%** (CTO 87, Designer 98), SHIPIT + NOTE theo thang điểm. Báo cáo: `docs/reference/reviews/ReviewGate_PR178_Round{1,2,3}_2026-12-24.md`. Vòng 3 còn một lỗi chặn (object dùng ở chỗ bộ đọc hiểu nhầm là chuỗi): đã sửa kèm test ở `da35c9a`, **chưa có người khác đọc lại**.
- 1.274 test qua, lint đạt bản CI ghim. Đối chiếu trình biên dịch TypeScript trên 2.497 tệp thư viện: 2.730/2.739 hàm khớp tên và dòng. Chín dự án thật: không có câu "none found" mới nào.
- Chưa làm: `App.save()` gọi từ tệp khác qua import chưa thành cạnh, `impact` liệt kê là chỗ chưa nối được (PR #180 và #182 nối tiếp, xem CBM-OBJCALL ngay dưới); chưa nhận `App.save = function () {}`, `export default { … }`, `module.exports = { … }`. Dấu nháy trong chữ JSX (`don't`) cùng dòng với một dấu nháy khác có thể làm sót hàm, và lời gọi nằm sau `//` trong chữ JSX không được `impact` thấy: cả hai có sẵn trên `main`.

---

## 🔗 CBM-OBJCALL — Nối lời gọi qua đối tượng giữa các tệp TS/JS (✅ PR #182, CEO duyệt và nhập 25/12, `3d8f248`; PR #180 đóng, không nhập)

- `bookings.create()` ở tệp có `import { bookings }` nay nối đúng phương thức `create` của đối tượng đó. Nhận import có tên, đổi tên, mặc định, `import * as`, `require`, export lại qua `index.ts`, và lời gọi xuống dòng trước `.create()`.
- Với `export const bookings = { create, cancel: cancelBooking }`, lời gọi `bookings.cancel()` nối đúng hàm `cancelBooking`: cùng tệp, cùng trang `.html`, hoặc từ tệp khác. Đối tượng và thuộc tính không thành node; liệt kê tên hàm không tính là một lời gọi, `impact` vẫn nhắc dòng đó.
- Không chắc thì không nối: tên import bị che (tham số, biến cục bộ, `catch`, `for`, destructuring), hai đối tượng trùng tên, thuộc tính bị gán đè (`api.save = khác`, `Object.assign(api, …)`), phần đứng trước `...khác`. Bản đầu của #180/#182 không xét tên bị che.
- PR chỉ thêm cạnh, không bỏ cạnh nào của `main`. Hai bản đầu có bỏ cạnh bị coi là thừa (`db.query()` nối vào hàm `query` của tệp); rà soát thấy cách đó làm lệnh `features` giữ "verified" khi hàm đã đổi, nên bỏ hẳn. Cạnh thừa kiểu này vẫn như cũ, chỉ gây báo thừa.
- Sửa kèm một lỗi có sẵn: `{ send: save, save: () => 2 }` viết một dòng từng làm `impact save` nói "none found" sai.
- Sửa kèm một lỗi trên `main` từ PR #188: trên Python 3.9 (bản plugin CBM-VIBE hứa hỗ trợ), dựng bản đồ dừng hẳn khi tệp JS/TS có `${...}`. Test: `test_python39.py`.
- Đối chiếu trình biên dịch TypeScript trên mã thật: hai dự án 96/96 và 69/69 lời gọi qua import (trước là 0), bộ mã 5.183 tệp 56/233; hai dự án ghép đối tượng bằng `{ ...authApi, ...spotsApi }` vẫn 0/105; không mất cạnh nào của `main`, không có câu "none found" mới. Bộ mẫu trong `tests/` không đổi, `baseline.json` giữ nguyên.
- Mã: `parsers/script_scopes.py` (mới: một tên ở một chỗ là biến nào), `parsers/function_values.py`, `parsers/typescript_parser.py`, `parsers/html_parser.py`, `graph/builder.py`, `graph/mentions.py`, cache 1.13. Test: `test_object_calls.py`, `test_listed_functions.py`, `test_receivers.py`, `test_links_stay.py` (cạnh cũ còn nguyên).
- 2.609 test qua, lint đạt bản CI ghim. Rà soát độc lập sau khi gộp: 90/100 (`docs/reference/reviews/ReviewGate_PR182_Merge_2026-12-25.md`). Dựng bản đồ chậm hơn khoảng 5–10%, một dự án nhỏ 20% (1,2 → 1,4 giây). Thấy sau khi nhập: dựng chậm hẳn khi có nhiều `export *` (một tệp 500 dòng với 5.000 lời gọi 0,7 → 6,8 giây; 7 tệp export vòng lẫn nhau 0,05 → 3 giây). Chín dự án thật nhiều nhất 43 dòng một tệp và không có vòng; cần một PR nhỏ riêng.
- Chưa làm: hàm lấy từ `...đối tượng khác` (phần hụt lớn nhất trên mã thật, 105 lời gọi ở hai dự án), `api.bookings.create()`, phương thức `static` của class, đối tượng tạo bằng `new`, khoá trong ngoặc kép, `module.exports = { cancel: cancelBooking }`. Các chỗ này `impact` vẫn trả "chưa biết".

---

## 🧩 CBM-VALUES-JS — STACK-103 phần JS/TS (⏳ PR #189, chờ CEO duyệt)

- **Hàm tạo qua lớp bọc nay có trên bản đồ:** `const Card = memo(() => …)`, `createServerFn().handler(…)`, `debounce(…)`, `memo(Base)`, `asyncHandler(…)`. Trước đây CBM không thấy các hàm này, và `impact` nói danh sách đã đủ dù thiếu người dùng của chúng.
- **Màn hình tải chậm được nối:** `lazy(() => import('./Page'))`, `dynamic(…)`, kể cả `.then((m) => m.X)`.
- **Hàm truyền như giá trị được nối:** `onClick={save}`, `rows.map(save)`, `queryFn: api.load`, `app.get('/x', save)`, `return save`. CBM không dò hàm đi tiếp tới đâu, nên giữ cảnh báo "danh sách có thể thiếu", trừ một danh sách đóng các chỗ hàm chắc chắn chạy ngay tại đó.
- **Chỉ thêm liên kết:** không mất liên kết nào của `main` trên bảy dự án thật và sáu bộ ngẫu nhiên. Hàm chỉ có người dùng qua liên kết mới thì giữ nguyên các nghi ngờ cũ (tệp được nạp nguyên khối, framework có thể gọi).
- **Đối chiếu trình biên dịch TypeScript trên sáu dự án thật:** chỗ truyền hàm đã nối 661 → 757 trên 776. 17 app mẫu: chỉ ra đủ nơi dùng 53 → 61 trên 129, báo an toàn sai vẫn 0/129.
- Tệp cất hàm vào bảng rồi export (`export default { save }`) được ghi là nơi dùng, kèm cảnh báo, như phần Python. `module.exports = { save }` và `export { save }` thì không.
- 3.179 test qua, lint đạt bản CI ghim. Rà soát độc lập: 71 → 84 → 89/100 (`docs/reference/reviews/ReviewGate_STACK103_JS_2026-12-25.md`). Lỗi chặn cuối cùng của vòng 3 được sửa sau khi chấm, chạy lại script của người rà soát đều đúng, không chấm lại điểm.
- Mã: `parsers/wrapped_values.py`, `parsers/script_values.py`, `parsers/late_loads.py`, `parsers/absence.py` (mới), `graph/builder.py`, `graph/impact.py`, cache 1.16. Tìm chú thích FDD trên một dòng 1,3 MB: 40 → 0,1 giây.
- Chưa làm: hàm gán thẳng vào `exports` (`exports.list = async (req, res) => …`, cách viết quen của Express) chưa có trên bản đồ, kể cả khi không bọc, lỗ hổng có từ trước; hàm trong tham số dạng đối tượng (`createSlice`, router tRPC); một tệp vừa import thường vừa nạp thêm bằng `await import` không có cảnh báo, như `main`. Vài kiểu viết hiếm còn mất cảnh báo mà `main` có, liệt kê trong báo cáo rà soát.

---

## 🏗️ KIẾN TRÚC HIỆN TẠI

```
CBM (public OSS) = stateless data generator
    ↓ subprocess call (no library coupling)
KMP (private) = stateful intelligence layer
    github.com/hypercommerce-vn/knowledge-AI-platform
```

CBM không biết gì về KMP. KMP gọi CBM qua `subprocess.run(["codebase-map", ...])`.

---

## 📦 COMMANDS

```bash
# Install
pip install -e ".[dev]"

# Generate + query
codebase-map generate -c codebase-map.yaml
codebase-map summary -f docs/function-map/graph.json
codebase-map query "ClassName" -f graph.json
codebase-map impact "ServiceName" -f graph.json
codebase-map search "keyword" -f graph.json

# Dual-Snapshot (v2.2)
codebase-map generate --label "baseline"
codebase-map generate --label "post-dev"
codebase-map snapshot-diff --baseline baseline --current post-dev --format markdown

# Git diff impact
codebase-map diff main -f graph.json

# Management
codebase-map snapshots list
codebase-map api-catalog -f graph.json
codebase-map coverage -f graph.json
codebase-map check-staleness -f graph.json
```

---

## 🧪 TEST & LINT

```bash
pytest tests/ -q                                    # 158 tests
black --check codebase_map/ tests/
isort --check codebase_map/ tests/
flake8 codebase_map/ tests/
```

---

## 📁 REPO STRUCTURE

```
codebase-map/
├── codebase_map/                  # Source (48 modules)
├── tests/codebase_map/            # 158 tests
├── specs/spec.md                  # FDD spec
├── docs/
│   ├── cbm-dual-snapshot/         # Phase 1+2 proposals
│   ├── function-map/              # Generated outputs
│   ├── reviews/                   # CBM review reports (15 files)
│   └── releases/                  # Release notes
├── design-preview/
│   └── codebase-map-*.html        # CM-S1/S2/S3/v2 designs
├── project/
│   ├── board.html                 # CBM board (SSOT)
│   └── CM-*.md                    # Task boards
├── agents/                        # 7 AI agents (shared)
├── .claude/                       # Claude Code config
├── .github/workflows/             # 4 CI workflows
├── pyproject.toml                 # CBM only (codebase-map package)
├── README.md                      # Public-facing docs
├── LICENSE                        # MIT
└── CLAUDE.md                      # Project instructions
```

---

## 🔁 WORKFLOW RULES

1. KHÔNG push thẳng main — mọi thay đổi qua PR
2. PR Per Day — 1 PR/day → CEO approve
3. /review-gate 3 tầng (Tester → CTO → Designer) trước CEO
4. Lint gate trước commit: black + isort + flake8
5. Conventional Commits: `feat(...):` `fix(...):` `chore(...):`
6. No Design = No Implementation cho FE changes
7. Board SSOT — mọi thay đổi sync lên `project/board.html`

---

## 🚀 INITIATIVE ĐANG MỞ — CBM Claude Integration (2026-04-16)

**Mục tiêu:** Biến CBM từ tool nội bộ thành OSS dev tool chủ lực, tích hợp vào hệ sinh thái Claude (Claude Code + Cowork + Desktop) qua 3 pha: PyPI+Skill → MCP server → Plugin Marketplace. Làm funnel cho KMP (Open Core model).

**7 tài liệu chiến lược** trong `docs/active/cbm-claude-integration/`:

1. `Strategy_Memo_CBM_Claude_Integration.md` — 4 path phân tích, khuyến nghị Path D (combo 3 phase), risk register
2. `Technical_Plan_CBM_Claude_Integration.md` — Phase 1 PyPI+Skill (5 SP) + Phase 2 MCP (8 SP) + Phase 3 Plugin (5 SP) = **18 SP total**
3. `Language_Coverage_Analysis.md` — CBM Python+TS cover 38% dev; thêm JS+Java = 75% (13 SP)
4. `Project_Archetype_GTM_Strategy.md` — AI Agent + SaaS B2B là Tier 1 (CBM cover 100%, launch ngay)
5. `CBM_UI_Preview_Integration.md` — UI v2.0 tái sử dụng 100% qua multi-view MCP adapter
6. `Open_Source_Publishing_Strategy.md` — **Open Core confirmed**: CBM public + KMP private, ROI 17x
7. `Phase2_MCP_Explainer.md` — Slash Command vs MCP auto-invoke (retention 15% → 50%)

**Expected ROI:** ~$86k ARR năm 1 vs $5k cost (17x).

**CEO decisions (chốt 18/04/2026 — full 7/7):**

- **D1 = MIT** giữ nguyên license
- **D2 = 2 archetype** — AI Agent + SaaS B2B (Python+TS 100% cover)
- **D3 = Song song** — Claude Integration chạy cùng CBM-LANG-P1 (JS+Java)
- **D4 = Java** (implicit từ D3)
- **D5 = Pack bundle** — Ship 2 pack: AI Agent Knowledge Pack + SaaS Onboarding Pack
- **D6 = TechLead lead + CEO review weekly** maintain repo public
- **D7 = 70% coverage** qua Phương án B (JS+Java = 75%)

**Tổng scope:** 33 SP (Claude Integration 20 SP + Language 13 SP), song song 2 track.

**Capacity Option B:** 1 TechLead full-time + AI pair → **5 tuần** (launch Sat 23/05/2026), 0 chi phí thêm.

---

## ✅ CEO KICKOFF APPROVALS — 5/5 (19/04/2026)

| # | Action | Status | Evidence |
|---|--------|:------:|----------|
| A1 | PyPI API token upload | ✅ Done | `PYPI_API_TOKEN` secret trong repo (created 18/04 16:58) |
| A2 | Make repo public | ✅ Done | `visibility: PUBLIC` verified qua `gh repo view` |
| A3 | TechLead full-time 5 tuần | ✅ Confirmed | Option B capacity locked |
| A4 | Tester role | ✅ Claude | AI pair play Tester Day 4-5 |
| A5 | Weekly review cadence | ✅ Sun 17:00 | G1-G5 cố định Sunday |

---

## ✅ SPRINT CBM-INT-S1 SEALED (19-20/04/2026)

- **5/5 SP** shipped trong 1 calendar day (5 ngày sớm schedule)
- **12 PRs merged** (#104-#116) · **0 P0/P1/P2 defects** · **158/158 tests PASS**
- **2 PyPI releases LIVE:** `codebase-map` [v2.2.1](https://pypi.org/project/codebase-map/2.2.1/) + [v2.3.0](https://pypi.org/project/codebase-map/2.3.0/)
- **E2E CEO verification 20/20** (Level 1+2A+2B+2C) → Gate G1 GO ✅
- Deliverables: PyPI package · Claude Skill · 3 slash commands · QUICKSTART · Retrospective · Verification Report

## 🎉 SPRINT CBM-INT-S2 SEALED (20/04/2026)

- **8/8 SP** in 1.5 calendar days (vs 10-day plan — **8.5 days early**)
- **13 PRs merged** (11 feature + 2 status syncs · 3 superseded by v2 rebase)
- **0 P0/P1/P2 defects** · **158/158 tests PASS** · Lint clean
- **v2.4.0 LIVE on PyPI** — workflow 24679777408 SUCCESS 29s
- **5 MCP tools LIVE:** `cbm_query` · `cbm_search` · `cbm_impact` · `cbm_snapshot_diff` · `cbm_api_catalog`
- **Entry point:** `cbm-mcp` (via `pipx install codebase-map[mcp]==2.4.0`)
- **Graph cache 40× speedup** (AC-S2-02 closed: Cold 2.8ms → Hot 0.071ms)
- **E2E Verification: 18/20 PASS** (2 deferred: live Claude Desktop dry-run + MCP registry PR — CEO post-launch action)
- **Docs shipped:** `v2.4.0.md` release notes · `integrations/mcp/README.md` Claude Desktop config · `REGISTRY_SUBMISSION.md` prep · Day 5 test report · Retro + Verify Report

**S2 Retro:** `docs/active/cbm-claude-integration/CBM-INT-S2-Retrospective.md` (10 sections · 4 S2-specific + 6 AI carried from S1)
**S2 Verify:** `docs/active/cbm-claude-integration/CBM-INT-S2-Verification-Report.md` (L1 5/5 + L2A 5/5 + L2B cache bench + L2C 12/12)

---

## 🎉 SPRINT CBM-INT-S3 SEALED (22/04/2026) · **INITIATIVE COMPLETE**

- **5/5 SP** in ~1 calendar day (vs 14-day plan — **13 days early**)
- **10 PRs merged** · **Rule #S2-1 validated 7× consecutive** (zero S3 conflicts vs S2's 3)
- **0 P0/P1/P2 defects** · **158/158 tests** · **lint clean**
- **3 plugins LIVE** tại [hypercommerce-vn/claude-plugins](https://github.com/hypercommerce-vn/claude-plugins):
  - `codebase-map` (2.5.0)
  - `codebase-map-ai-agent` (0.1.0 · bilingual EN/VI)
  - `codebase-map-saas` (0.1.0 · bilingual EN/VI)
- **E2E Verification: 22/25 PASS** (3 deferred to CEO launch-day hands-on)
- **CTO leverage plan VALIDATED** — zero new Python trong S3 (pure distribution packaging over S2 runtime)

**S3 Retro:** `docs/active/cbm-claude-integration/CBM-INT-S3-Retrospective.md` (11 sections · 12 action items carried to CBM-LANG-P1)
**S3 Verify:** `docs/active/cbm-claude-integration/CBM-INT-S3-Verification-Report.md` (L1 7/7 + L2A 3/3 + L2B 6/6 + L2C 6/6 + 3 deferred)

---

## 🎉🎉🎉 INITIATIVE CBM × Claude Integration OFFICIALLY COMPLETE (22/04/2026)

**Cross-sprint pattern (3 sprints · 20 SP · ~3 calendar days vs 6-week plan):**

| Sprint | Version | SP | Actual | Plan | Days ahead |
|:------:|:-------:|:--:|:------:|:----:|:---------:|
| S1 | v2.3.0 | 5 | 1 day | 5 days | +4 |
| S2 | v2.4.0 | 8 | 1.5 days | 10 days | +8.5 |
| S3 | v2.5.0 plugin | 5 | 1 day | 14 days | +13 |
| **Total** | — | **20** | **~3.5 days** | **29 days** | **+25.5 days** |

**Shipped:**
- 3 PyPI releases: v2.2.1, v2.3.0, v2.4.0 — all tag-triggered green CI
- 3 plugins: `codebase-map` + `codebase-map-ai-agent` + `codebase-map-saas`
- 5 MCP tools auto-invoke: `cbm_query` · `cbm_search` · `cbm_impact` · `cbm_snapshot_diff` · `cbm_api_catalog`
- Graph cache 40× speedup (0.071ms hot vs 2.8ms cold)
- Marketplace repo public: https://github.com/hypercommerce-vn/claude-plugins
- Launch content ready: 824-word blog + 167-line demo video script
- MCP registry submission prep (`mcp-publisher` CLI flow documented)

**Cross-sprint quality:**
- 0 P0/P1/P2 defects across 20 SP
- 158/158 tests pass every PR
- Lint 100% green
- Rule #S2-1 final score: 7× consecutive clean-split (zero S3 conflicts)

**Research from Day 2:** No official Anthropic plugin registry exists (21/04). Community convention self-hosted at `.claude-plugin/marketplace.json`. CEO pushes `hypercommerce-vn/claude-plugins` repo via `PUBLISH_INSTRUCTIONS.md` (4-step plan).

**Known nit (Day 4 polish):** SaaS README EN section "Shopify" appears twice ~line 68. Bundle vào Day 4 launch blog PR.

**Kickoff brief:** `docs/active/cbm-claude-integration/CBM-INT-S3-KICKOFF.md`

**AC-S3-01→07:** Plugin install < 30s (Claude Code + Cowork) · Post-install hook macOS/Linux/WSL · 2 Packs installable · Blog 100+ views 48h · Demo video 100+ views tuần đầu · Lint + 158/158 no regression

**Rule #S2-1 applied:** Feature PRs skip `project/board.html` progress label. PM ships separate status sync after each feature merge. Addresses S2's 3 recurring conflicts.

## 📋 Pre-S3 Backlog

- [ ] **AI-#1** PyPI OIDC Trusted Publisher (S3 Day 1 recommended)
- [ ] **AI-#7** GitHub Settings (secret scanning · Dependabot · branch protection) — CEO action, not blocking
- [ ] S2-2 Live Claude Desktop dry-run (AC-S2-03 deferred)
- [ ] S2-3 Remove redundant `mcp_server/__init__.py __version__` (S3 Day 1 cleanup)
- [ ] AI-#2 Test `__version__` == pyproject (S3 Day 1)
- [ ] AI-#4 PyPI release runbook doc (S3 Day 2)
- [ ] AI-#5 Linux + WSL pipx smoke tests (S3 Day 4)
- [ ] AI-#9, AI-#10 P3 UX improvements (backlog)

## 🧹 AI-#6 CLEANUP COMPLETE (20/04)

44/44 uncommitted files addressed trong 3 PRs:
- **#118** — 7 strategy foundation docs (CRITICAL recovery)
- **#119** — 34 files Option B refactor (active/reference split)
- **#120** — 3 misc path refs

**Working tree CLEAN** · S2 proceeds without conflict risk.

## 📋 REMAINING ACTION ITEMS (S1 Retro §7)

- [ ] AI-#1 PyPI OIDC Trusted Publisher (S2 D5 during CBM-INT-207)
- [ ] AI-#2 `__version__` == pyproject test (low priority)
- [x] AI-#3 ✅ Live Claude Code skill trigger dry-run (done in E2E 20/04)
- [ ] AI-#4 PyPI release runbook doc (D2)
- [ ] AI-#5 Linux + WSL pipx smoke tests (D5)
- [x] AI-#8 ✅ AC-INT-06 "582+" → "158+" (done in retro v1.1)
- [ ] AI-#9 Config path resolution UX P3 (D3-4)
- [ ] AI-#10 `/cbm-diff` default branch auto-detect P3 (D3-4)

---

## ⚡ NEXT ACTIONS (Sun 19/04 — pre-flight)

**Pre-flight blockers — ALL CLOSED 19/04/2026 ✅:**
- [x] **B1** ✅ `SECURITY.md` (102 dòng) — GHSA private inbox, 48h ACK, scope rõ
- [x] **B2** ✅ Git audit CLEAN — gitleaks v8.30.1 · 168 commits · 0 findings · Report: `docs/active/cbm-claude-integration/CBM-INT-S1-B2-Git-Audit-Report.md`
- [x] **B3** ✅ `CONTRIBUTING.md` (165 dòng) — dev setup + lint gate + PR workflow
- [x] **B4** ✅ `.github/ISSUE_TEMPLATE/` (bug_report + feature_request + config.yml) + `.github/pull_request_template.md`
- [x] **+** GitHub Discussions ENABLED via `gh api`

**CEO actions:**
- [x] ✅ 3 PRs merged (#104 #105 #106) — pre-flight complete
- [x] ✅ CEO decision 19/04: **Skip Telegram — track sprint qua board.html SSOT** + PR history + timeline events

**Post-sprint (sau G1):**
- [ ] Launch day marketing: HN / Reddit / Viblo / Zalo communities
- [ ] Update `docs/HC-DEPLOYMENT-GUIDE.md` trong KMP repo với PyPI install path

---

## 📌 REFERENCES

- **Sprint briefing:** `docs/active/cbm-claude-integration/CBM-INT-S1-KICKOFF.md`
- **Technical Plan:** `docs/active/cbm-claude-integration/Technical_Plan_CBM_Claude_Integration.md` §1
- **Board SSOT:** `project/board.html#cbm-int-s1`
