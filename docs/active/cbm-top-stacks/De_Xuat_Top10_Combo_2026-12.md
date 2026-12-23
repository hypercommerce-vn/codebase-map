# Đề xuất: mở rộng CBM ra 10 combo vibecoding phổ biến nhất

> **Ticket:** FDD-TOOL-CODEMAP · **Mã đợt việc:** CBM-STACK
> **Ngày:** 23/12/2026 · **Trạng thái:** ✅ CEO duyệt kế hoạch ngày 23/12/2026
> **Số liệu:** đo trong tháng 12/2026, trừ chỗ ghi khác. Dữ liệu và script ở [`do-luong/`](do-luong/)

## 1. Kết luận

1. **Nên mở rộng, nhưng bắt đầu từ độ đúng, chưa phải từ số ngôn ngữ.** Mười combo dưới đây chỉ xoay quanh TypeScript/JavaScript và Python, hai họ CBM đã đọc được. Riêng Tauri có thêm một ít Rust.
2. **CBM hiện báo an toàn sai.** Trên 14 app mẫu, bản `main` cũ bỏ sót hoàn toàn nơi gọi của 89 trên 97 hàm. PR #151 đã nhập ngày 23/12, giảm còn 58.
3. **CBM chưa nối được màn hình → API → bảng dữ liệu.** Đây là chuỗi người vibecoding cần thấy nhất, và là phần phải làm mới.
4. **Đề xuất ba đợt, 31 SP, 14 PR.** Đợt 1 sửa độ tin cậy, đợt 2 nối năm stack web TypeScript, đợt 3 thêm Python web và app desktop.
5. **Java nên bỏ khỏi kế hoạch gần.** Trong 492 repo có Claude tham gia, Java chỉ chiếm 1,2% (chưa tính app Android, cũng 1,2%).

## 2. Mười combo

Cách đo: lấy mẫu 950 repo GitHub công khai có dấu vết công cụ AI trong tháng 12/2026, rồi đọc cây tệp và tệp khai báo thư viện. Mỗi ô là phần trăm repo ứng dụng của nhóm đó.

| # | Combo | Claude (492) | Cursor (100) | Lovable (150) | v0 (100) | Replit (99) |
|---|---|---|---|---|---|---|
| 1 | TypeScript · **Vite React** + Supabase hoặc Node API | 6,7 | 13,0 | 29,3 | 10,0 | **66,7** |
| 2 | TypeScript · **Next.js** + Supabase hoặc DB riêng | 6,7 | 11,0 | 0 | **61,0** | 2,0 |
| 3 | TypeScript · **TanStack Start** + Supabase | 0,4 | 3,0 | **65,3** | 4,0 | 4,0 |
| 4 | JavaScript · **HTML/JS thuần**, không framework | **21,5** | **19,0** | 0 | 11,0 | 2,0 |
| 5 | Python · **script, CLI, AI/ML** | 13,0 | 14,0 | 0 | 1,0 | 2,0 |
| 6 | TypeScript · **Node** (API Express/Hono, CLI) | 5,3 | 3,0 | 0 | 3,0 | 5,1 |
| 7 | TypeScript · **Desktop** (Electron, Tauri) | 6,1 | 6,0 | 0 | 1,0 | 1,0 |
| 8 | TypeScript · **Expo / React Native** | 2,4 | 2,0 | 2,0 | 0 | 7,1 |
| 9 | TypeScript + Python · **React/Next + FastAPI** | 2,4 | 2,0 | 0,7 | 1,0 | 5,1 |
| 10 | Python · **web** (FastAPI, Django/Flask, Streamlit) | 3,3 | 1,0 | 0 | 2,0 | 2,0 |
| | **Tổng 10 combo** | **68** | **74** | **97** | **94** | **97** |

**Cách xếp hạng.** Chưa có nguồn công khai nào đo tỉ lệ combo đầy đủ trong dự án do AI viết, nên thứ hạng này do mình tính: trung bình của nhóm trợ lý code (Claude, Cursor) và nhóm dựng app (Lovable, v0, Replit), mỗi bên một nửa.

**Độ chắc.** Sáu hạng đầu luôn nằm trong bảy hạng đầu khi đổi trọng số thành 30/70 hay 70/30; Desktop dao động từ hạng 6 đến 8. Hạng 8 đến 10 sít nhau. Tính thuần điểm, Go, Rust và một nhóm gộp (C/C++, Shell, Lua) đứng ngay trên Python web. Em chọn Python web vì hai lý do: nó đứng hạng 8 nếu chỉ tính repo tạo trong tháng 12, và nó dùng chung phần việc với combo 9.

**Ba điểm đáng chú ý**

- **TanStack Start tăng rất nhanh.** Lovable chuyển app mới sang nền này từ 13/05/2026. Trong repo Lovable tạo riêng tháng 12, nó chiếm 88%.
- **HTML/JS thuần đứng đầu nhóm Claude**, đúng kênh khách CEO đã chọn. Nó thường bị bỏ sót vì không có tên framework.
- **Supabase là nền dữ liệu đáng ưu tiên nhất.** 79% repo Lovable và 23% repo v0 dùng nó. Lượt tải `supabase-js` từ 01 đến 21/12 gấp 10,7 lần cùng kỳ 2025. Lượt tải gồm cả máy tự động, nên chỉ dùng để xem xu hướng.

## 3. CBM đang đọc được tới đâu

Đo trên 17 app mẫu nhỏ tự viết, cùng nghiệp vụ khách hàng và đăng nhập. Đáp án viết tay theo mã nguồn, qua hai vòng rà soát độc lập. Bảng dưới là `main` ngày 23/12/2026, sau khi nhập PR #151.

| Combo | Tìm thấy hàm | Nối đúng lời gọi giữa hai hàm | Đúng địa chỉ API | Báo an toàn sai |
|---|---|---|---|---|
| 1 · Vite React + Supabase | 9/9 | 6/7 | 0/1 | 2/8 |
| 2 · Next.js + Supabase | 10/10 | 8/9 | 0/2 | 2/7 |
| 3 · TanStack Start | **4/8** | **1/5** | 0/1 | **6/7** |
| 4 · HTML/JS thuần | 6/8 | **1/5** | – | **7/8** |
| 5 · Python script | 12/12 | 9/14 | – | 3/12 |
| 6 · Express (Node API) | 8/8 | 5/5 | 0/3 | 2/7 |
| 7 · Electron | 9/11 | 5/5 | – | 4/9 |
| 7 · Tauri | **4/12** | **3/11** | – | **8/11** |
| 8 · Expo | 9/9 | 5/5 | – | 0/5 |
| 9 · React + FastAPI | 15/15 | 9/12 | 0/3 | 4/13 |
| 10 · Django | 7/7 | 2/4 | 0/3 | **5/7** |
| 10 · Streamlit | 4/4 | 2/2 | – | 0/4 |

"Báo an toàn sai" là hàm có nơi khác dùng tới nhưng `impact` không báo được nơi nào, gồm cả hàm không có trong bản đồ.

So trước và sau PR #151 trên 14 app (chưa gồm Python script, Electron, Tauri; có năm stack ngoài top 10 là Nuxt, SvelteKit, Flutter, SwiftUI, Laravel):

| Chỉ số | Trước PR #151 | Sau PR #151 |
|---|---|---|
| Báo an toàn sai | 89/97 | 58/97 |
| Nối đúng lời gọi giữa hai hàm | 6/79 | 40/79 |
| Nối đúng lời gọi từ cấp mô-đun | 0/22 | 5/22 |
| Đúng địa chỉ API | 0/21 | 0/21 |
| Nối màn hình với API | 0/15 | 0/15 |
| Nối code với bảng dữ liệu | 1/24 | 1/24 |

> **Đính chính 23/12/2026:** bản đầu của đề xuất ghi báo an toàn sai 61/69 → 31/69 và lời gọi 6/80 → 39/80. Rà soát độc lập cho thấy đáp án lúc đó thiếu quan hệ và chưa tính ảnh hưởng từ màn hình sang API. CBM không kém đi, thước đo đầy đủ hơn. Mức cải thiện nhờ PR #151 là 92% xuống 60%, không phải 88% xuống 45%.

**Nguyên nhân chính**

- `impact` in "[OK] No impact found" cả khi hàm không có trong bản đồ (`codebase_map/cli.py`, hàm `_cmd_impact`). Người dùng hiểu thành "sửa thoải mái".
- Tệp không đọc được (`.html`, `.vue`, `.dart`...) bị bỏ qua mà không báo.
- Hàm được truyền đi như một giá trị thì không được nối, ví dụ `queryFn: fetchCustomers` hay `action={login}`.
- Hàm tạo qua lớp bọc không được nhận ra, ví dụ `createServerFn().handler(...)` của TanStack Start.
- Địa chỉ API không được đọc từ `route.ts`, `router.get(...)` hay `@router.get(...)`.
- Bản đồ chưa có khái niệm "màn hình" và "bảng dữ liệu".

## 4. Đối thủ và chỗ đứng của CBM

Số sao lấy từ GitHub ngày 23/12/2026.

| Công cụ | Sao | Giấy phép | Điểm mạnh |
|---|---|---|---|
| Graphify | 164 nghìn | Apache-2.0 | Khoảng 40 ngôn ngữ |
| Understand Anything | 97 nghìn | MIT | Plugin Claude Code, giải thích bằng AI |
| CodeGraph | 81 nghìn | MIT | Hơn 20 ngôn ngữ, nhận route Next.js, Expo, TanStack, SvelteKit, Nuxt |
| codebase-memory-mcp | 50 nghìn | MIT | 165 ngôn ngữ, ghép lời gọi HTTP với route |
| GitNexus | 49 nghìn | Cấm thương mại | Nối route → nơi gọi → bảng Supabase, Prisma |

- **Không nên cạnh tranh bằng số ngôn ngữ.** Khoảng cách quá xa.
- **Nối màn hình với API là điều kiện để vào sân**, không còn là điểm khác biệt.
- **Chỗ còn trống mà em thấy có ba:**
  - Phân quyền dữ liệu của Supabase (RLS, luật quyết định ai đọc được bảng nào). Tìm trong mã nguồn cả năm công cụ, em không thấy phần xử lý nào.
  - Trả lời trung thực "chưa biết" khi công cụ không đọc được.
  - Báo cáo tiếng Việt cho người không đọc code, gắn với tiêu chí nghiệm thu, tức hướng CBM-VIBE.

Em mới đọc README và tìm từ khoá trong mã của họ, chưa chạy thử công cụ nào.

## 5. Kế hoạch

### Đợt 0 · Dọn đường (không tính SP)

Nhập PR #151 trước, vì mọi việc bên dưới xây trên PR này. Hiện có 12 PR đang mở, cũ nhất từ 13/11.

### Đợt 1 · Không báo an toàn sai (9 SP, 4 PR)

| Mã | Việc | SP |
|---|---|---|
| STACK-101 | Đưa bộ đo 14 app mẫu vào CI, thêm app mẫu cho Python script và desktop. Số tụt là CI đỏ | 2 |
| STACK-102 | `impact` trả một trong ba kết quả: có ảnh hưởng, chưa thấy nơi gọi, **chưa biết**. Liệt kê tệp đã bỏ qua. Áp cho CLI, MCP và skill | 2 |
| STACK-103 | Nối hàm truyền như giá trị và hàm tạo qua lớp bọc | 3 |
| STACK-104 | Đọc `<script>` trong tệp `.html` và hàm dùng chung giữa các tệp `.js` | 2 |

**Nghiệm thu:** trên app mẫu của 10 combo, không còn trường hợp nào có ảnh hưởng mà báo "[OK]". Hoặc chỉ ra nơi gọi, hoặc nói "chưa biết".

### Đợt 2 · Nối màn hình → API → dữ liệu cho web TypeScript (16 SP, 7 PR)

Bản đồ sẽ có loại điểm mới (màn hình, API, bảng), nên **cần design được duyệt trước khi code** theo quy tắc số 5.

| Mã | Việc | SP |
|---|---|---|
| STACK-201 | Thêm loại điểm màn hình, API, bảng. Mỗi framework là một bộ nhận diện riêng cắm vào | 3 |
| STACK-202 | Next.js: `page`, `route.ts`, server action | 2 |
| STACK-203 | TanStack Start (`createFileRoute`, `createServerFn`) và React Router | 3 |
| STACK-204 | Express và Hono: phương thức, địa chỉ, tiền tố khi ghép router | 2 |
| STACK-205 | Ghép `fetch`/`axios` với API tương ứng | 2 |
| STACK-206 | Supabase: `from`, `rpc`, edge function, đọc tệp migration, chỉ ra bảng chưa bật RLS | 3 |
| STACK-207 | Expo Router | 1 |

**Nghiệm thu:** trên app mẫu, đúng địa chỉ API ≥ 90%, nối màn hình với API ≥ 80%, nối code với bảng ≥ 90%. Kèm chạy thử trên ít nhất hai dự án thật mỗi combo.

**Giới hạn của phần RLS:** CBM chỉ đọc được khi dự án có tệp migration. Trong mẫu, 42% repo Lovable có `supabase/migrations`; một phần khác để SQL ở `drizzle/migrations`. Không có tệp thì phải báo "chưa biết", không được báo "an toàn".

### Cổng quyết định · Người dùng thử

Trước khi sang đợt 3, cho **5 người vibecoding dùng thử** bản đợt 2 trên dự án của chính họ. PyPI ghi 37 lượt tải gói `codebase-map` trong tháng qua, nên chưa có căn cứ thực tế nào cho thấy thêm stack sẽ kéo thêm người dùng.

### Đợt 3 · Python web và desktop (6 SP, 3 PR)

| Mã | Việc | SP |
|---|---|---|
| STACK-301 | FastAPI, Flask, Django: đọc đúng địa chỉ API, kể cả tiền tố | 2 |
| STACK-302 | Nối React với FastAPI; trang Streamlit | 1 |
| STACK-303 | Electron (`ipcRenderer` ↔ `ipcMain`) và Tauri (`invoke` ↔ `#[tauri::command]`) | 3 |

**Nghiệm thu:** cùng ngưỡng với đợt 2, trên app mẫu của combo 7, 9 và 10.

### Chưa làm

Java, Go, Rust, .NET, Laravel, Flutter, Swift, Kotlin, Vue, Svelte. Đo lại mỗi quý bằng script có sẵn. Thêm một stack khi nó vượt 5% nhóm Claude, hoặc khi có ít nhất ba người dùng thật cần.

## 6. Lựa chọn kỹ thuật

**Giữ bộ đọc TypeScript hiện có, thêm lớp nhận diện framework. Chưa chuyển sang tree-sitter.**

- Skill CBM-VIBE phải chạy bằng Python 3.9 có sẵn trên Mac, không cài gì. Bản tree-sitter hiện hành cần Python 3.11, bản liền trước cần 3.10, và cả hai phải cài gói nhị phân.
- Với Next.js, Vite, Expo và Express, bộ đọc đã tìm thấy 100% hàm trong app mẫu. Lỗi nằm ở khâu nối.
- **Khi nào xem lại:** nếu trên dự án thật tỉ lệ tìm thấy hàm dưới 95%, hoặc khi cần Dart, Swift. Lúc đó thêm tree-sitter dạng tuỳ chọn, không bắt buộc.

## 7. Rủi ro

| Rủi ro | Cách xử lý |
|---|---|
| App mẫu nhỏ và tự viết, số đẹp chưa chắc đúng ngoài đời | Bắt buộc chạy dự án thật ở nghiệm thu đợt 2 và 3 |
| Mẫu GitHub nghiêng về người biết code; người không rành kỹ thuật ít có mặt | Kiểm lại bằng 5 người dùng thử |
| Framework đổi nhanh, như Lovable chuyển nền giữa năm | Mỗi framework một bộ nhận diện riêng; đo lại mỗi quý |
| Đối thủ thêm RLS trước | Đưa STACK-206 lên sớm trong đợt 2, ngay sau STACK-201 |
| PR tồn đọng làm các đợt chồng lên nhau | Không mở đợt mới khi đợt trước chưa nhập hết |

## 8. Quyết định của CEO

CEO duyệt cả kế hoạch ngày 23/12/2026, theo các khuyến nghị dưới đây. PR #151 đã được nhập vào `main` cùng ngày (`a065193`).

| Mã | Câu hỏi | Khuyến nghị đã duyệt |
|---|---|---|
| QĐ-1 | Duyệt 10 combo và thứ tự ba đợt? | Duyệt |
| QĐ-2 | Nhập PR #151 trước khi bắt đầu? | Có. Không nhập thì đợt 1 phải làm lại phần PR này đã sửa |
| QĐ-3 | Thay sprint CBM-LANG-P1 (JS + Java, 13 SP) bằng CBM-STACK? | Thay. Phần JS nằm trong đợt 1–2, Java bỏ |
| QĐ-4 | Có dừng sau đợt 2 để chờ 5 người dùng thử? | Có |

## 9. Cách đo và giới hạn

- **Mẫu GitHub:** chọn ngẫu nhiên khung giờ từ 01 đến 21/12/2026 (v0 đến 22/12). Repo được nhận qua dấu vết công cụ trong commit, khớp ít nhất 98,9% khi kiểm lại từng nhóm. Repo commit nhiều dễ được chọn hơn. Chỉ có repo công khai.
- **Nhãn combo:** kiểm tay lượt cuối đúng 23/25 (92%, khoảng tin cậy khoảng 75–98%). Agent viết luật cũng là agent kiểm, chưa có người kiểm độc lập. Chênh lệch vài điểm phần trăm giữa hai combo vì vậy không có ý nghĩa.
- **Chưa lấy mẫu:** Bolt, Base44, Codex.
- **App mẫu Electron và Tauri:** chưa đối chiếu với tài liệu chính thức và chưa được build thật.
- **Bộ đo CBM:** nằm ở `tests/stacks/` (PR #177), chạy `python -m tests.stacks.report`. Số ở mục 3 lấy từ đó. `bench-2026-12.json` và hai script `make_fixtures.py`, `run_bench.py` là lần đo đầu, giữ lại để đối chiếu: đặt biến `CBM_MAIN` và `CBM_VIBE` trỏ tới hai bản mã nguồn, chạy `make_fixtures.py` rồi `run_bench.py`. Hai lần chạy cho cùng kết quả, lần sau trên `main` ngày 23/12.
- **Không dùng để xếp hạng:** nghiên cứu "Claude Code picks" của Amplifying, vì framework đã cố định sẵn trong bốn repo mẫu của họ.

## 10. Nguồn

- GitHub: [Octoverse 2026](https://blog.github.com/news-insights/octoverse/octoverse-commits-pushes-reach-new-highs-in-2026-as-developers-build-with-agents/) (số liệu tháng 9). TypeScript là ngôn ngữ chính ở 35% repo tạo năm 2026 có dấu hiệu agent, so với 24% ở repo không có
- [Stack Overflow Developer Survey 2026](https://survey.stackoverflow.co/2026/technology/data) (công bố tháng 10, lập trình viên nói chung): React 41,5%, Next.js 20,6%, FastAPI 18,5%
- Stack mặc định: [Lovable changelog](https://docs.lovable.dev/changelog) · [v0 FAQ](https://v0.app/docs/faqs) · [Base44](https://docs.base44.com/developers/app-code/overview/introduction) · [Google AI Studio](https://ai.google.dev/gemini-api/docs/aistudio-build-mode)
- Nghiên cứu có đo: [arXiv 2606.23130](https://arxiv.org/html/2606.23130v4) (9.041 app từ Claude Code và Lovable, 96% là web) · [arXiv 2611.38347](https://arxiv.org/html/2611.38347v1) (335 repo tự nhận "vibe-coded")
- [Amplifying: What Claude Code Actually Chooses](https://amplifying.ai/research/claude-code-picks)
- Lượt tải: API công khai của npm (01–21/12/2026) và pypistats.org (tra ngày 23/12/2026)
