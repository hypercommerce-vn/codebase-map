<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Review Gate: PR #170 Round 1

- Ngày: 2026-12-02
- Mode: Remote Full, vòng 1/3
- PR: https://github.com/hypercommerce-vn/codebase-map/pull/170 (`fix(mcp): cap mcp SDK below 2 so cbm-mcp starts + release runbook, CI smoke, /cbm-diff base`)
- Head review: `5b36bf0` (4 commit: `ec6a355`, `be37349`, `d226f33`, `5b36bf0`); base `c1f4508` (main hiện đã tiến thêm 2 commit nhờ #171, GitHub báo `MERGEABLE / CLEAN`)
- Người rà soát: worker agent (Tester + CTO), không dùng kết luận của phiên điều phối; mô tả PR coi là lời khẳng định cần kiểm

---

## Bước 1: Phân loại PR

10 tệp, +596/-15. Không tệp nào trong `codebase_map/` (parser, graph, exporter, CLI) bị đụng tới (`git diff main...HEAD --stat` không có dòng nào của `codebase_map/`).

| Nhóm | Tệp |
|---|---|
| Sửa lỗi (lõi) | `pyproject.toml` (cap `mcp>=1.27.0,<2`), `tests/codebase_map/test_mcp_server_tools.py`, 2 README nhắc phiên bản `mcp` |
| CI/Config | `.github/workflows/ci.yml` (job `pipx-smoke`, `test` cài `.[dev,mcp]`, `notify`), `tests/codebase_map/test_version_sync.py` |
| Tài liệu | `docs/active/RELEASE-RUNBOOK.md` (404 dòng) |
| Lệnh Claude | 3 bản `cbm-diff.md` (giống hệt nhau, `cmp` xác nhận) |

**Phân loại: Bug fix** (kèm CI/Docs đi theo). Theo bảng Bước 1: **Tester verify fix + CTO A+C+E + Designer C+D (nếu HTML)**. PR không có HTML/D3 nên **Designer skip**.

Xử lý điểm khi một tầng/chiều không áp dụng (lệnh gốc không quy định, nên ghi rõ cách chuẩn hoá ở đây):
- Designer: bỏ, theo Bước 5 `Final = CTO Score`.
- CTO chỉ chấm A + C + E (60 điểm theo bảng). Chiều C (Parser Accuracy, 25đ) gồm các mục "mọi function được parse", "call graph", "layer", "metadata", "orphan"; PR không sửa dòng parser/graph nào nên **không có gì để chấm điểm cộng**. Không cho điểm tặng: loại C khỏi mẫu số, `Final = (A + E) / 35`. Ngưỡng AUTO BLOCK của C không kích hoạt vì không có thay đổi nào để làm lệch parser, đã kiểm bằng hồi quy bên dưới (254 nodes / 1321 edges, 278 test pass, `codebase_map/` không đổi).
- Trong chiều A, hai mục "AST parsing logic" và "Graph builder" không áp dụng; tôi đọc lại 5 mục thành logic của chính các thay đổi (xem bảng A).

---

## Tầng 1: Tester

Venv sạch dưới scratch dir, Python 3.14.3.

### Xác nhận lỗi và bản sửa (kiểm thật)

| Kiểm | Kết quả |
|---|---|
| Cài từ `pyproject.toml` của `main` + extra `mcp` (`git archive main`) | pip resolve `mcp 2.3.0` |
| `cbm-mcp </dev/null` trên bản đó | **`AttributeError: 'Server' object has no attribute 'list_tools'`** tại `mcp_server/server.py:72`, exit 1. Lỗi đúng như PR mô tả |
| Cài cây PR `.[dev,mcp]` | resolve `mcp 1.30.0`; `cbm-mcp </dev/null` exit **0** |
| Cận dưới: `mcp==1.27.0` + 2 file test mới + `cbm-mcp </dev/null` | 5 passed; exit 0 (PR nói chưa kiểm 1.27–1.29, nay đã kiểm đúng 1.27.0) |
| Test mới `test_mcp_server_tools.py` chạy trên venv `mcp 2.3.0` (cây PR) | **2 failed** với đúng `AttributeError`; tức bộ test thật sự bắt được lỗi (không phải test luôn xanh) |
| `pytest tests -q` có `mcp` | **278 passed** |
| `pytest tests -q` không có `mcp` | **276 passed, 1 skipped** (file test MCP skip nhờ `importorskip`) |

### Functional và hồi quy

| Check | Kết quả |
|---|---|
| Smoke CLI của job `pipx-smoke` (cấu hình nhúng trong job, chạy ở scratch với `codebase_map` symlink) | `--version` = 2.4.0; `generate` ra `graph.json` có nội dung; `total_nodes` = **254** (> 10, khớp con số 254 trong PR); `summary` hiện 254 nodes / 1321 edges |
| `search generate`, `impact GraphBuilder`, `query` | trả kết quả đúng (6 kết quả; 4 node bị ảnh hưởng; node không tồn tại báo `[NOT FOUND]`) |
| `formats: [json, html]` | tạo `graph.json` 353 KB + `index.html` 629 KB |
| Edge: đường nguồn không tồn tại | exit 0, 0 nodes, **không có thông báo lỗi rõ ràng** (tồn tại từ trước, không do PR; ghi ở Ghi chú) |
| Không chạy được | cấu hình HC thật (không có trên máy này); `codebase-map-self.yaml` (có nguồn `knowledge_memory/` không còn trong repo) |
| Lint bản CI pin (black 24.10.0, isort 5.13.2, flake8): `codebase_map/` | PASS cả 3 |
| Lint thêm trên 2 file test mới (CI không lint `tests/`) | PASS cả 3 |

### Thử đoạn shell `/cbm-diff` trong repo tạm (bash và zsh)

| Tình huống | `BASE_REF` |
|---|---|
| clone, `origin/HEAD` -> main | `origin/main` |
| clone, `origin/HEAD` -> develop, có thêm nhánh `main` cục bộ | `origin/develop` (đúng thứ tự ưu tiên) |
| chỉ có `master`, không remote | `master` |
| chỉ có nhánh `trunk` | `NONE` (rồi hỏi người dùng, đúng quy định) |
| remote có `origin/main` nhưng không có `main` cục bộ | `origin/main` (git mới tự đặt `origin/HEAD` khi fetch) |
| có cả `main` và `master` | `main` |
| chạy trong zsh | cùng kết quả |
| `codebase-map diff origin/main -f ...` | chấp nhận ref dạng `origin/X` |

Không kiểm: `/cbm-diff` trong phiên Claude Code thật (khớp với PR nói).

### Kiểm CI

`gh pr checks 170`: **toàn bộ pass** (generate, impact, lint, notify, pipx-smoke 19s, snapshot-impact, test 3.10/3.11/3.12, website).

**Tester: PASS.**

---

## Tầng 2: CTO (A + C + E; Designer skip)

### A. Code Logic & Correctness (25đ): 24

| Mục (đọc lại theo nội dung PR) | Điểm | Bằng chứng |
|---|---|---|
| Bản sửa đúng nguyên nhân | 5/5 | `pyproject.toml:41` `mcp>=1.27.0,<2`; tái hiện lỗi trên `main`, hết lỗi trên cây PR, cả hai đầu 1.27.0 và 1.30.0 đều chạy |
| Edge case của logic mới | 5/5 | `/cbm-diff`: 6 tình huống trên đều đúng, không có tình huống nào đoán bừa; `test_version_sync` đọc đúng bảng `[project]` bằng regex (Python 3.10 không có `tomllib`) |
| Không hardcode/dữ liệu giả | 5/5 | Không có |
| Xử lý lỗi | 5/5 | `importorskip("mcp")`, `2>/dev/null` có đường lui; `timeout 20` biến treo thành exit 124 |
| Logic CI đúng | 4/5 | `needs: [lint, test, generate, pipx-smoke]` (`ci.yml:263`), biểu thức `needs.pipx-smoke.result` với id có gạch nối hợp lệ, cả hai nhánh pass/fail của `notify` đều tính tới job mới, extra `.[dev,mcp]` đúng, job chạy xanh trên CI. **-1:** bản sao `claude-plugins-repo/plugins/codebase-map/README.md:88` vẫn ghi `mcp>=1.27.0` không cap, trong khi 3 bản `cbm-diff.md` của chính thư mục `claude-plugins-repo/` được sửa cùng PR; hai bản README của `plugins/` và `integrations/` đã sửa. Lệch nội bộ nhỏ (runbook Step 2b có nhắc đồng bộ `claude-plugins-repo` ở lần release sau) |

### C. Parser Accuracy & Graph Integrity (25đ): không áp dụng, loại khỏi mẫu số

`codebase_map/` không đổi. Hồi quy: 254 nodes / 1321 edges, 278 test (gồm test parser) pass. AUTO BLOCK không kích hoạt.

### E. Production Readiness (10đ): 9

| Mục | Điểm | Bằng chứng |
|---|---|---|
| Lint pass | 3/3 | black + isort + flake8 pin CI sạch; file test mới cũng sạch |
| CI chạy thành công | 3/3 | Tất cả check xanh. Job mới và biểu thức `notify` chạy xanh lần đầu ngay trong PR |
| Không dead code / import thừa | 2/2 | flake8 sạch; không có import thừa trong 2 test mới |
| Comment `# HC-AI | ticket: FDD-TOOL-CODEMAP` | 1/2 | Có trên `ci.yml:200`, `pyproject.toml:39`, cả 2 file test. **Thiếu** trên `docs/active/RELEASE-RUNBOOK.md` (dòng 1 là tiêu đề, không có marker; các báo cáo review khác dùng `<!-- HC-AI ... -->` ở đầu file) |

### Các điểm CTO đã kiểm và thấy đúng

- **Runbook so với repo:** `publish-pypi.yml` chạy khi đẩy tag `v*`, chỉ build + `twine check` + upload, không chạy test, dùng `secrets.PYPI_API_TOKEN` và environment `pypi`, đúng như runbook. Tag `v2.5.0` có thật, nằm trên `main`, và run publish của nó (headBranch `v2.5.0`) kết thúc `failure`; PyPI chỉ có `2.2.1, 2.3.0, 2.4.0` (đã gọi PyPI); `pyproject.toml` còn `2.4.0`. Bốn nơi version: `pyproject.toml:7`, `codebase_map/__init__.py:4`, `mcp_server/__init__.py:10`, `README.md:5` và `:274`: đúng. "Lần release tốt gần nhất ~30 giây": `BRIEF.md:193` ghi 29s, đúng. Lệnh lint trong runbook khớp `ci.yml`. Tên workflow `CI — Codebase Map` khớp.
- **Ràng buộc phụ thuộc:** `<2` hợp lý vì server dùng API 1.x; đã chặn đúng phiên bản hỏng; cổng cảnh báo trong runbook về bản 2.4.0 đã phát hành hỏng là chính xác.
- **Tests có khả năng fail:** đã chứng minh trên `mcp 2.3.0`. `test_version_sync` chưa bị bẻ thử, nhưng phép so sánh trực tiếp rõ ràng.
- **Quy tắc `CLAUDE.md`:** Conventional Commits (`fix(mcp)`, `chore(ci)`, `docs(release)`, `fix(commands)`) đạt; không push thẳng `main` (nhánh `fix/mcp-sdk-cap-and-release-backlog`).
- **Board (Rule #8):** PR không đụng `project/board.html` và `BRIEF.md`. Lý do PR nêu là #166 và #167 đang sửa hai tệp này: **đã xác minh**, cả hai vẫn OPEN và cả hai sửa `BRIEF.md` + `project/board.html`. **Chấp nhận** làm hoãn có điều kiện, vì sửa chung sẽ tạo xung đột chồng, nhưng Rule #8 ghi "không có ngoại lệ": cần có PR đồng bộ board ngay sau khi #166/#167 vào `main` (ghi các mục: fix MCP cap, `pipx-smoke`, runbook, `/cbm-diff`). Không tính là lỗi chặn của PR này. (Chú ý: main đã nhận #171 sửa board trong ngày; không ảnh hưởng PR.)

---

## Tổng kết điểm

| Tầng | Điểm |
|---|---|
| Tester | PASS |
| CTO A | 24/25 |
| CTO C | không áp dụng (loại khỏi mẫu số) |
| CTO E | 9/10 |
| Designer | skip |
| **CTO chuẩn hoá** | **33/35 = 94.3%** |

Final = CTO = **94.3%** (cách chuẩn hoá nêu ở Bước 1; nếu coi C là 25/25 theo "không đổi" thì 58/60 = 96.7%; điểm trừ giống nhau).

## Verdict

**Vòng 1, 94.3% (< 100%): chưa SHIPIT theo bảng Bước 6, nhưng Tester PASS và không có lỗi chặn về chức năng.** Bảng chỉ cho SHIPIT khi 100% (vòng 1-2) hoặc ≥ 90% ở vòng 3. Hai mục dưới đây là việc duy nhất giữa PR và 100%, mỗi mục sửa vài dòng. Đề xuất: sửa hai mục rồi chạy vòng 2 để lên SHIPIT, hoặc CEO chấp nhận SHIPIT + NOTE sớm.

### Cần sửa để đạt 100% (không chặn chức năng)

1. `docs/active/RELEASE-RUNBOOK.md:1`: thiếu marker `<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->` (CLAUDE.md Critical Rule #2). (-1 ở E)
2. `claude-plugins-repo/plugins/codebase-map/README.md:88`: còn `mcp>=1.27.0`; đổi thành `mcp>=1.27.0,<2` cho khớp 2 README đã sửa. (-1 ở A)

### Ghi chú (không chặn, không trừ điểm)

- `.github/workflows/ci.yml:27-35`: lint chỉ chạy trên `codebase_map/`; `mcp_server/` và `tests/` không nằm trong cổng lint (đã kiểm tay: sạch). Có từ trước PR.
- `docs/active/RELEASE-RUNBOOK.md` (Step 2): `README.md:5` và `:274` vẫn là bước thủ công, `test_version_sync` không phủ; runbook nói rõ điều này.
- `/cbm-diff`: nếu không có `origin/HEAD` và chỉ có nhánh remote (không có nhánh `main` cục bộ) thì đoạn shell trả `NONE` rồi hỏi người dùng. Đó là hành vi an toàn, chấp nhận được; nhánh `main` cục bộ cũ hơn `origin/main` có thể làm lệch căn cứ, nhưng chỉ khi `origin/HEAD` thiếu.
- Từ trước PR: `generate` với đường nguồn không tồn tại trả exit 0, 0 node, không báo lỗi (Edge case của Tester).
- Việc đồng bộ board/BRIEF sau khi #166 và #167 vào main phải làm (xem phần Board).

### Chưa kiểm được

- Lệnh `pipx inject --force codebase-map 'mcp<2'` cho người dùng 2.4.0 (không cài pipx để dùng ở đây; PR khẳng định đã thử, tôi không tái tạo). `pipx install .` cục bộ cũng chưa thử, nhưng CI `pipx-smoke` xanh làm bằng chứng.
- `mcp` 1.28 và 1.29 (đã kiểm 1.27.0 và 1.30.0).
- Python 3.10/3.11 cục bộ (venv chạy 3.14.3; CI 3.10-3.12 xanh).
- HC project thật; `/cbm-diff` trong phiên Claude Code; WSL.
- Chưa chạy `impact` (Bước 4.5) vì PR không chạm code của `codebase_map/`; mức rủi ro ghi là thấp.
