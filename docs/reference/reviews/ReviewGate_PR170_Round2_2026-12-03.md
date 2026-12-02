<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Review Gate: PR #170 Round 2

- Ngày: 2026-12-03
- Mode: Remote Full, vòng 2/3
- PR: https://github.com/hypercommerce-vn/codebase-map/pull/170
- Head đã review ở vòng 1: `5b36bf0`. Vòng 2 chấm cây làm việc có **2 sửa đổi chưa commit** (chưa có trên PR/CI)
- Vòng trước: Round 1 94.3% (33/35). Báo cáo: `ReviewGate_PR170_Round1_2026-12-02.md`
- Cách chuẩn hoá điểm giữ nguyên vòng 1: bug fix, Designer skip, chiều C không áp dụng (loại khỏi mẫu số), `Final = (A + E) / 35`

---

## Phạm vi thay đổi kể từ vòng 1

`git status --short` + `git diff`: đúng hai tệp đã sửa, ngoài ra chỉ có file báo cáo vòng 1 (untracked):

| Tệp | Thay đổi |
|---|---|
| `docs/active/RELEASE-RUNBOOK.md` | thêm dòng 1 `<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->` (+1 dòng) |
| `claude-plugins-repo/plugins/codebase-map/README.md` | dòng 88: `mcp>=1.27.0` thành `mcp>=1.27.0,<2` |

## Tầng 1: Tester

Hai thay đổi đều là tài liệu (một comment HTML, một chuỗi trong README), không chạm mã, test, CI hay metadata gói. Không chạy lại pytest/lint vì không có gì để ảnh hưởng; kết quả vòng 1 (278 passed có `mcp`, 276 passed + 1 skipped không `mcp`, lint pin CI sạch, `cbm-mcp </dev/null` exit 0 trên `mcp` 1.27.0 và 1.30.0, exit 1 trên `mcp` 2.3.0 của `main`) giữ nguyên. Kiểm lại:

| Check | Kết quả |
|---|---|
| Dòng thêm vào runbook | Comment HTML hợp lệ ở dòng 1, tiêu đề `# PyPI Release Runbook` đứng ngay sau; runbook không tự tham chiếu số dòng của chính nó nên không lệch |
| Dòng README mirror | Giờ **giống byte-với-byte** bản `plugins/codebase-map/README.md:88` (`git diff` cho thấy blob hash `69295ae`, trùng bản vòng 1 đã sửa) |
| Quét lại cả repo các câu nêu yêu cầu `mcp` | Xem bên dưới |

**Tester: PASS.**

### Quét lại: còn câu nào nêu `mcp` không cap, hay tệp AI-written nào của PR thiếu marker?

`grep` toàn repo (trừ `.git`) cho `mcp>=`, `mcp==`, `mcp.*1.27`:

- Đã cap: `pyproject.toml:41`, `integrations/mcp/README.md:18`, `plugins/codebase-map/README.md:88`, `claude-plugins-repo/plugins/codebase-map/README.md:88`; runbook mô tả đúng cả bản cũ lẫn bản có cap (`:28`, `:30`, `:117`, `:303`).
- Còn `mcp>=1.27.0` không cap nhưng **là lịch sử, không phải phát biểu về yêu cầu hiện hành**: `docs/releases/v2.4.0.md:50,72,79` (ghi chú phát hành của bản 2.4.0 đã xuất bản, đúng với thực tế bản đó); `docs/active/cbm-claude-integration/*` (`mcp==1.27.0`, báo cáo xác minh cũ; `KICKOFF` rủi ro R-S2-1); `project/board.html:1958,2372` (dòng nhật ký sự kiện PR #121, mốc lịch sử). Không sửa, đúng.
- Manifest/hook của các plugin không ghi phiên bản `mcp` (chỉ `codebase-map[mcp]>=2.4.0`, đã được runbook Step 2b nêu để nâng ở lần release sau).
- Không còn bản README nào khác ở `plugins/*` hay `claude-plugins-repo/plugins/*` nhắc yêu cầu `mcp`.

Marker `HC-AI` trên 10 tệp của PR (đếm bằng `grep -c`): `ci.yml` 5, `pyproject.toml` 2, 2 file test 1+1, `RELEASE-RUNBOOK.md` 1 (mới). Ba bản `cbm-diff.md` (0), `integrations/mcp/README.md` (0), `plugins/codebase-map/README.md` (0) không có marker. Xét từng loại:
- 3 bản `cbm-diff.md` là lệnh slash có YAML frontmatter ở đầu tệp (đặt comment lên dòng 1 sẽ làm hỏng frontmatter); toàn bộ `*.md` anh em trong `integrations/claude-code/commands/` và `plugins/codebase-map/commands/` cũng không có marker, và bản `cbm-diff.md` trên `main` cũng 0. Đây là quy ước hiện hành của loại tệp này; vòng 1 đã không trừ điểm, vòng 2 giữ nhất quán.
- 2 README: thay đổi 1 chuỗi phiên bản trong tệp có sẵn, không thêm khối AI mới.
→ Không tìm thấy tệp thứ ba bị thiếu marker mà vòng 1 bỏ sót theo quy ước của repo. Ghi nhận ở Ghi chú để CEO/PM quyết định có muốn marker trên lệnh slash hay không.

---

## Tầng 2: CTO (A + C + E; Designer skip)

| Dim | Vòng 1 | Vòng 2 | Bằng chứng |
|---|---|---|---|
| A. Logic & Correctness | 24/25 | **25/25** | Điểm trừ duy nhất (vòng 1) là README mirror lệch; nay đã cap và khớp 2 README kia. Quét lại không còn lệch nào khác |
| C. Parser Accuracy | n/a | n/a | `codebase_map/` vẫn không đổi |
| E. Production Readiness | 9/10 | **10/10** | Điểm trừ duy nhất (vòng 1) là runbook thiếu marker; nay có ở dòng 1 |
| **CTO chuẩn hoá** | 33/35 = 94.3% | **35/35 = 100%** | |

Quy tắc không đổi: không thể "tặng" điểm. Điểm E mục CI (3) và lint (3) dựa trên run vòng 1 trên `5b36bf0`; hai thay đổi vòng 2 không nằm trong run đó (xem "Chưa kiểm được").

## Score & Verdict

Final = CTO = **100%** (94.3% -> 100%)

✅ **SHIPIT** → chuyển CEO review, **với điều kiện hai sửa đổi được commit và push vào nhánh PR** (hiện mới ở cây làm việc). Sau push, CI chỉ cần chạy lại như thường lệ; các thay đổi chỉ là tài liệu.

### Còn mở (không trừ điểm, không chặn)

- Board Rule #8: `project/board.html` + `BRIEF.md` chưa đồng bộ; lý do (PR #166, #167 vẫn mở khi review vòng 1) đã chấp nhận; cần PR đồng bộ board ngay sau khi hai PR đó vào `main`. Đầu mục cần ghi: cap `mcp<2`, job `pipx-smoke`, runbook, `/cbm-diff` đọc nhánh mặc định, và việc nâng plugin minimum ở lần release kế tiếp.
- Lint CI chỉ phủ `codebase_map/` (`ci.yml:27-35`), không phủ `mcp_server/` và `tests/` (có từ trước PR).
- Các ghi chú vòng 1 khác không đổi (`generate` với đường nguồn không tồn tại không báo lỗi; hai dòng version trong `README.md` là bước thủ công).

### Chưa kiểm được

- CI trên hai sửa đổi mới (chưa push). Không kỳ vọng ảnh hưởng vì chỉ là tài liệu.
- Các mục "chưa kiểm" ở vòng 1 vẫn còn: `pipx inject --force ... 'mcp<2'`, `mcp` 1.28/1.29, Python 3.10/3.11 cục bộ, dự án HC thật, `/cbm-diff` trong phiên Claude Code, WSL.
