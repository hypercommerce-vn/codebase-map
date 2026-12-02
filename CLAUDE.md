# CLAUDE.md — Codebase Map
> **Orchestrator file. Đọc file này đầu tiên mỗi session.**
> Version: 1.0 | Created: 05/04/2026 | Migrated from HC repo

---

## 🧑‍💼 PRODUCT OWNER

- **Tên:** Đoàn Đình Tỉnh — CEO & Founder, Hyper Commerce
- **Email:** hypercdp@gmail.com
- **Cách làm việc:** Trả lời tiếng Việt, ưu tiên business impact, output là file hoàn chỉnh

---

## ⛔ CRITICAL RULES

1. **KHÔNG push thẳng lên `main`** — mọi thay đổi phải qua PR
2. **Comment AI code:** `# HC-AI | ticket: FDD-TOOL-CODEMAP` trên mọi block AI-generated
3. **Lint gate trước mỗi commit:** `black --check . && isort --check . && flake8`
4. **Conventional Commits:** `feat(parser):`, `fix(exporter):`, `chore(ci):`
5. **No Design = No Implementation** — FE component phải có design approved trước
6. **PR Per Day Mandatory** — mỗi Day implement → 1 PR → review-gate → CEO approve
7. **Review Gate 3 tầng:** Tester → CTO → Designer (trước CEO)
8. **Board là Single Source of Truth (SSOT)** — CEO chỉ tham chiếu duy nhất `project/board.html` (Codebase Map) để nắm toàn bộ dự án. **Mọi thay đổi** (code, task, docs, design, config, PR, decision...) **PHẢI được phản ánh** lên board. Không có ngoại lệ. Bao gồm: cập nhật task status, thêm mới task, bổ sung reference link tài liệu, PR history, timeline decisions, sprint progress, acceptance criteria. Board phải luôn đầy đủ và chính xác nhất tại mọi thời điểm. (KMP project moved to separate repo: https://github.com/hypercommerce-vn/knowledge-AI-platform)

---

## 📋 PROJECT OVERVIEW

**Codebase Map** — Standalone function dependency graph generator.
Gắn vào bất kỳ Python/TypeScript project nào qua YAML config.

| Field | Value |
|-------|-------|
| **Repo** | https://github.com/hypercommerce-vn/codebase-map (**PRIVATE**) |
| **Parent project** | Hyper Commerce (HC) — nhưng repo độc lập |
| **HC config** | `codebase-map.yaml` trong HC repo root |
| **Tech** | Python 3.10+ · AST · D3.js (bundled) · PyYAML |
| **Install** | `pipx install "git+ssh://git@github.com/hypercommerce-vn/codebase-map.git"` (private — cần SSH key hoặc PAT) |

---

## 📁 REPO STRUCTURE

```
codebase-map/
├── CLAUDE.md                          ← file này
├── BRIEF.md                           ← trạng thái hiện tại (cập nhật mỗi session)
├── .claude/
│   ├── settings.json                  ← security deny/allow rules
│   ├── commands/
│   │   ├── review-gate.md             ← /review-gate — 3 tầng review
│   │   ├── implement.md               ← /implement — 7 bước implement
│   │   ├── review.md                  ← /review — 5D code review
│   │   ├── ci-watch.md                ← /ci-watch — CI auto-fix
│   │   └── security-audit.md          ← /security-audit — 3 tầng security
│   └── specs/
│       └── FDD-TOOL-CODEMAP/          ← spec per ticket
├── agents/
│   ├── README.md                      ← 7 AI agents overview
│   ├── cto/SKILL.md                   ← CTO: code quality, architecture
│   ├── techlead/SKILL.md              ← TechLead: implementation, review
│   ├── project-manager/SKILL.md       ← PM: sprint tracking, risk
│   ├── product-owner/SKILL.md         ← PO: backlog, scope, sign-off
│   ├── business-analyst/SKILL.md      ← BA: spec, business rules
│   ├── designer/SKILL.md              ← Designer: D3.js/HTML review
│   └── tester/SKILL.md               ← Tester: functional, regression
├── codebase_map/
│   ├── __init__.py                    ← version
│   ├── __main__.py                    ← python -m entry
│   ├── cli.py                         ← CLI: generate, query, impact, search, summary
│   ├── config.py                      ← YAML config loader
│   ├── parsers/
│   │   ├── base.py                    ← abstract BaseParser
│   │   └── python_parser.py           ← Python AST parser
│   ├── graph/
│   │   ├── models.py                  ← Node, Edge, Graph, LayerType, NodeType
│   │   ├── builder.py                 ← GraphBuilder orchestrator
│   │   └── query.py                   ← QueryEngine (search, impact, summary)
│   └── exporters/
│       ├── json_exporter.py           ← JSON output
│       ├── html_exporter.py           ← Interactive HTML (D3.js)
│       └── d3.v7.min.js              ← Bundled D3 (offline)
├── design-preview/
│   ├── codebase-map-v2-design.html    ← Design tổng thể v2.0 (CEO approved)
│   └── codebase-map-CM-S1-design.html ← Design chi tiết CM-S1 (CEO approved)
├── specs/
│   └── spec.md                        ← FDD spec đầy đủ (3 sprints, 29 tasks)
├── project/
│   └── CM-S1-TASK-BOARD.md            ← Task board sprint 1
├── .github/workflows/ci.yml           ← CI: lint + self-test
├── pyproject.toml                     ← pip installable
├── docs/
│   ├── cbm-dual-snapshot/             ← Dual-Snapshot CBM (v2.1 + v2.2)
│   │   ├── Proposal_Dual_Snapshot_CBM.md       ← Proposal v1.1 + CEO decisions
│   │   ├── CTO_Review_Dual_Snapshot.md         ← CTO review 48/60 + effort estimate
│   │   ├── CTO_CI_Integration_Proposal.md      ← CI Phương án B + YAML templates
│   │   ├── CBM-PHASE1-TASK-BOARD.md            ← Sprint Phase 1 (v2.1, 7 SP)
│   │   ├── CBM-PHASE2-TASK-BOARD.md            ← Sprint Phase 2 (v2.2, 12 SP)
│   │   ├── CBM-Dual-Snapshot-Design.html       ← Design preview (6 tabs)
│   │   └── CBM-Implementation-Specs.md         ← Technical specs đầy đủ
│   ├── reviews/                       ← Review gate reports
│   ├── releases/                      ← Release notes
│   ├── sessions/                      ← Session state files
│   └── function-map/                  ← Legacy function map docs
├── setup.cfg                          ← flake8 config
├── codebase-map.example.yaml          ← sample config
├── templates/                         ← HTML templates (future)
└── tests/                             ← unit tests (future)
```

---

## 📚 DOCS MAP

| Khi cần... | Đọc file |
|------------|---------|
| Trạng thái hiện tại | **`BRIEF.md`** |
| FDD spec + sprint breakdown | **`specs/spec.md`** |
| Task board CM-S1 | **`project/CM-S1-TASK-BOARD.md`** |
| Design v2.0 tổng thể (active) | **`design-preview/active/codebase-map-v2-design.html`** |
| Design CM-S1 chi tiết (archive) | **`design-preview/archive/codebase-map-CM-S1-design.html`** |
| AI Agents overview | **`agents/README.md`** |
| Slash commands | **`.claude/commands/`** |
| Docs index + cấu trúc | **`docs/README.md`** |
| Onboarding | **`docs/active/ONBOARDING.md`** |
| Website dự án (build + deploy VPS) | **`website/README.md`** |
| CBM Claude Integration initiative | **`docs/active/cbm-claude-integration/`** (7 docs) |
| CBM Dual-Snapshot proposal | **`docs/reference/cbm-dual-snapshot/Proposal_Dual_Snapshot_CBM.md`** |
| CBM CTO review | **`docs/reference/cbm-dual-snapshot/CTO_Review_Dual_Snapshot.md`** |
| CBM CI integration | **`docs/reference/cbm-dual-snapshot/CTO_CI_Integration_Proposal.md`** |
| CBM Phase 1 task board | **`docs/reference/cbm-dual-snapshot/CBM-PHASE1-TASK-BOARD.md`** |
| CBM Phase 2 task board | **`docs/reference/cbm-dual-snapshot/CBM-PHASE2-TASK-BOARD.md`** |
| CBM Design preview | **`docs/reference/cbm-dual-snapshot/CBM-Dual-Snapshot-Design.html`** |
| CBM Implementation specs | **`docs/reference/cbm-dual-snapshot/CBM-Implementation-Specs.md`** |

---

## 🤖 AI AGENTS & SLASH COMMANDS

### 7 AI Agents (đọc `agents/README.md` để overview)

| Agent | File | Khi nào dùng |
|-------|------|-------------|
| CTO | `agents/cto/SKILL.md` | Architecture review, quality gate |
| Tech Lead | `agents/techlead/SKILL.md` | Implement, code review |
| PM | `agents/project-manager/SKILL.md` | Sprint tracking, risk |
| PO | `agents/product-owner/SKILL.md` | Scope, user stories, sign-off |
| BA | `agents/business-analyst/SKILL.md` | Spec, business rules, flows |
| Designer | `agents/designer/SKILL.md` | HTML/D3.js design review |
| Tester | `agents/tester/SKILL.md` | Functional test, regression |

### 5 Slash Commands (trong `.claude/commands/`)

| Command | Khi nào dùng |
|---------|-------------|
| `/review-gate` | **BẮT BUỘC** trước CEO review — 3 tầng |
| `/implement` | Bắt đầu implement feature — 7 bước |
| `/review` | Code review nhanh — 5D × 20đ |
| `/ci-watch` | CI fail — auto-fix + re-push |
| `/security-audit` | Security scan — 3 tầng |

---

## 🧭 PHÂN CẤP MODEL (CEO duyệt 21/11/2026)

**Nguyên tắc:** model cao nhất chỉ điều phối (lập kế hoạch, chia việc, quyết gate, báo cáo). Việc thực thi giao agent chạy model cấp dưới, mỗi lệnh giao việc khai rõ `model` + `effort`. Chuẩn gốc + bảng đầy đủ: `~/.claude/CLAUDE.md` (toàn cục) và `/Users/pro/Projects/canthuviet.vn/Docs/quan-ly/45 - [P1] Chuan_Phan_cong_Multi_AI_Agent_theo_Cap_Model_v1.0.html`.

**5 agent ghim sẵn trong `.claude/agents/` (ưu tiên gọi):**

| Agent | Model · effort | Khi nào dùng |
|-------|----------------|--------------|
| `builder-opus` | Opus · high | Mức 4: phần lõi nhiều tệp (parser AST, graph builder, diff engine, MCP), refactor lớn, rà bảo mật, gỡ conflict |
| `builder-sonnet` | Sonnet · medium | Mức 3: code theo spec, sửa lỗi khoanh vùng, viết pytest, viết CLI/slash command, tài liệu theo khuôn |
| `builder-haiku` | Haiku · medium | Mức 2: trích xuất hàng loạt, soát chính tả, cập nhật board.html/bang-dieu-hanh.html theo mẫu, quét tìm tệp |
| `gate` | Haiku · low | Chạy lint gate (black 24.10.0 + isort 5.13.2 + flake8) + pytest, báo QUA/RỚT, không sửa tệp |
| `reviewer` | Opus · high | Review tích hợp mã sản phẩm trước khi merge PR, rà Rule #2 + #4 + #5 + #8, chỉ đọc |

**Quy tắc tóm tắt (12 quy tắc đầy đủ ở `~/.claude/CLAUDE.md`):**
1. Mọi lệnh giao việc khai rõ `model` + `effort`. Fork thừa kế model phiên điều phối → không fork việc nặng.
2. Phiên điều phối không tự làm phần bậc dưới làm được. Ngoại lệ: ≤3 lệnh hoặc vài dòng sửa.
3. Mỗi agent một vùng tệp, không chồng. Agent **không commit**, không giao việc tiếp cho agent khác.
4. Gate bắt buộc sau mỗi phần việc. Rớt gate 2 lần → nâng bậc 1 nấc (Haiku → Sonnet → Opus), không nhảy thẳng lên model điều phối.
5. Việc tất định (validate, test, parse, lọc, thống kê) chạy bằng script, không giao model.
6. Mỗi vai trong `agents/<role>/SKILL.md` có **1 dòng Model mặc định** cho persona đó — áp khi role được nhận.

---

## 🔁 SESSION START PROTOCOL

```
Bước 1: Đọc CLAUDE.md (file này)
Bước 2: Đọc BRIEF.md (trạng thái hiện tại)
Bước 3: Đọc specs/spec.md nếu implement
Bước 4: Đọc design-preview/ nếu FE work
Bước 5: Bắt đầu làm
Bước cuối: Cập nhật BRIEF.md
```

---

## 🔁 SESSION END PROTOCOL

Cập nhật `BRIEF.md` + Board HTML (SSOT):
- Trạng thái sprint/tasks
- Quyết định quan trọng
- Vấn đề đang mở
- Next actions
- **`project/board.html`** (Codebase Map) — sync ALL: sprint progress, task status, PR history, timeline decisions, docs references, acceptance criteria

> **Rule #8 SSOT:** Board là nguồn duy nhất CEO tham chiếu. Mọi thay đổi trong session PHẢI phản ánh lên board trước khi kết thúc. Không có ngoại lệ.

---

## ⚡ ROADMAP

| Version | Sprint | Focus | SP | Status |
|---------|--------|-------|----|--------|
| **v1.0** | — | Core: parser + graph + CLI + HTML | 8 | ✅ Done |
| **v1.1** | CM-S1 | UX: sidebar tree, clusters, minimap, toolbar, D3 bundle | 15 | ✅ Done (06/04/2026) |
| **v1.2** | CM-S2 | Workflow: git diff, coverage, API catalog, /implement | 18 | ✅ Done (07/04/2026) |
| **v2.0** | CM-S3 | Multi-view: Executive, PR Diff, TS parser, responsive | 22 | ✅ Done (07/04/2026) |
| **v2.0.1** | Hotfix | Classifier fix, coverage hook, generate --diff | 3 | ✅ Done (08/04/2026) |
| **v2.1** | CBM-P1 | Graph metadata + snapshot versioning | 7 | ✅ Done (12/04/2026) |
| **v2.2** | CBM-P2 | Dual-snapshot diff engine | 12 | ✅ Done (12/04/2026) |
| **v2.5** | VIBE-106 | CBM Mod: status line + pane 3-tab (Graph/Timeline/Replay) + Claude Replay + hooks + toasts | 21 | ✅ Done (16/11/2026) |

---

## 🔧 DEVELOPMENT

```bash
# Setup
git clone https://github.com/hypercommerce-vn/codebase-map.git
cd codebase-map
pip install -e ".[dev]"

# Generate on HC project
codebase-map generate -c /path/to/HyperCommerce/codebase-map.yaml

# CLI commands
codebase-map query "create_customer" -f graph.json
codebase-map impact "CustomerService" -f graph.json
codebase-map search "pipeline" -f graph.json
codebase-map summary -f graph.json

# Lint before commit
black --check codebase_map/ && isort --check codebase_map/ && flake8 codebase_map/
```

---

*CLAUDE.md v1.3 — Codebase Map | Updated 18/04/2026 | Refactored docs/ → active/reference + design-preview/ → active/archive*
