# Các lệnh của công cụ và ý nghĩa kết quả

Mọi lệnh chạy tại thư mục gốc của dự án. `CBM` dưới đây là viết tắt của
`python3 "${CLAUDE_SKILL_DIR}/scripts/cbm.py"`. Lệnh nào thuộc nhóm
`features` cũng nhận `--json`; khi đó phần in ra chỉ gồm JSON. Lệnh trả mã
thoát khác 0 khi lỗi; với `--json`, lỗi có dạng `{"error": "..."}`.

## Mục lục

- [features status](#features-status) — ứng dụng có gì
- [features add](#features-add) — thêm hoặc sửa một tính năng
- [features criterion](#features-criterion) — thêm tiêu chí
- [features evidence](#features-evidence) — ghi bằng chứng
- [generate --label](#generate---label) — chụp trạng thái code
- [features impact](#features-impact) — thay đổi đụng tới gì
- [impact](#impact) — nơi nào đang dùng một đoạn xử lý
- [Cách công cụ xác định "liên quan"](#cách-công-cụ-xác-định-liên-quan)
- [Lệnh nào chạy được](#lệnh-nào-chạy-được)
- [Những điều công cụ không thấy](#những-điều-công-cụ-không-thấy)

## features status

```bash
CBM features status --json
```

| Trường | Ý nghĩa |
|---|---|
| `features[].id`, `name`, `summary` | Tính năng |
| `features[].screens[]` | Màn hình: `url` (địa chỉ trang, ví dụ `/dat-lich`) và `path` (file) |
| `features[].apis[]` | Điểm nhận dữ liệu: `url`, `methods` (GET, POST…), `path` |
| `features[].criteria[]` | Tiêu chí: `id`, `text`, `status`, `evidence` |
| `features[].counts` | Số tiêu chí theo `verified`, `needs_recheck`, `unchecked` |
| `features[].files.owned` | File thuộc tính năng |
| `features[].files.shared` | File dùng chung mà tính năng phụ thuộc |
| `features[].affects` | Các tính năng khác đang chạy chung code với tính năng này. Sửa tính năng này thì chúng "có thể bị ảnh hưởng theo" |
| `unowned_files[]` | File chưa thuộc tính năng nào: `path`, `kind` (`screen`, `api`, `other`), `url`, `used_by` (tính năng nào đang dùng) |
| `summary` | Tổng số tính năng, tiêu chí theo trạng thái, file chưa gán |

`features` rỗng nghĩa là chưa ai khai báo tính năng. Màn hình và điểm nhận
dữ liệu được nhận ra theo quy ước của Next.js (`app/**/page.tsx`,
`app/**/route.ts`, `pages/**`); với khung khác, `kind` là `other` và bạn tự
đọc code để biết file nào là màn hình.

## features add

```bash
CBM features add --id dat-lich --name "Đặt lịch" --summary "..." --files <mẫu> [<mẫu> ...]
CBM features add --id dat-lich --append --files <mẫu mới>     # thêm file, giữ phần cũ
```

- `--id`: chữ thường không dấu, số, gạch nối. Dùng lại `id` đã có là sửa
  tính năng đó.
- `--files`: mỗi mẫu là một file, một thư mục (lấy mọi thứ bên trong), hoặc
  mẫu có `*` và `?`. Dấu ngoặc vuông được hiểu nguyên văn, nên
  `"app/api/bookings/[id]/route.ts"` là đúng file đó. Luôn đặt mẫu trong
  dấu nháy.
- Một file được phép thuộc nhiều tính năng. Điểm nhận dữ liệu mà màn hình
  của hai tính năng cùng gọi thì ghi vào cả hai.
- Kết quả có `matched_files` (file khớp) và `unmatched_patterns` (mẫu không
  khớp file nào — thường là gõ sai đường dẫn; hãy sửa).

## features criterion

```bash
CBM features criterion --feature dat-lich --text "Giờ đã có người đặt thì không đặt được nữa." --json
```

Trả về `id` của tiêu chí (`dat-lich-1`, `dat-lich-2`…). Ghi nhớ `id` này để
ghi bằng chứng và đặt nhãn ảnh chụp.

## features evidence

```bash
CBM features evidence --criterion dat-lich-1 --kind manual --note "Chủ tiệm tự bấm thử ngày 15/11"
CBM features evidence --criterion dat-lich-2 --kind test --note "tests/booking.test.ts: từ chối giờ đã đặt"
```

- `manual`: một người đã tự thử và thấy đúng. Chỉ ghi khi người dùng nói họ
  đã thử.
- `test`: một bài kiểm thử tự động vừa chạy đạt và nó kiểm đúng tiêu chí đó.
- Bằng chứng gắn với code tại lúc ghi. Ghi lại lần nữa sẽ thay bằng chứng cũ.

## generate --label

```bash
CBM generate --label truoc-dat-lich-4
```

Chụp trạng thái code hiện tại dưới một nhãn. Chụp "trước" khi chốt xong tiêu
chí, chụp "sau" khi sửa xong. Hai nhãn dùng chung đuôi là `id` của tiêu chí
đầu tiên trong lần yêu cầu đó.

Khi không nhớ đã chụp những nhãn nào (ví dụ tiếp tục một việc từ cuộc trò
chuyện trước), xem danh sách:

```bash
CBM snapshots list
```

## features impact

```bash
CBM features impact --baseline truoc-dat-lich-4 --current sau-dat-lich-4 --json
```

| Trường | Ý nghĩa |
|---|---|
| `features[].touched` | `direct`: file của tính năng bị sửa. `indirect`: code mà nó phụ thuộc bị sửa. `none`: không bị đụng |
| `features[].behaviour_changed` | `false`: có sửa nhưng cách chạy không đổi (chỉ đổi thụt lề, dòng import, khai báo kiểu) |
| `features[].direct.files[]` | File của tính năng bị thêm, sửa, xoá (`change`: `added`, `modified`, `removed`) |
| `features[].direct.functions[]` | Đoạn xử lý bị thêm, xoá hoặc sửa (`change`: `added`, `removed`, `body`, `signature`) |
| `features[].indirect.files[]` | File dùng chung có phần ngoài các đoạn xử lý bị đổi (ví dụ một hằng số); `owners` là tính năng sở hữu file |
| `features[].indirect.functions[]` | Đoạn xử lý của tính năng khác mà tính năng này gọi tới, vừa bị sửa |
| `features[].criteria[]` | Từng tiêu chí với `status_before` và `status_after` |
| `unowned_changes[]` | File bị đổi mà không thuộc tính năng nào; `used_by` là các tính năng đang dùng nó |
| `unowned_changes[].behaviour_changed` | `false`: chỉ đổi khai báo kiểu, dòng import hoặc thụt lề, cách chạy không đổi. `true`: có code chạy bị đổi. Đừng suy điều này từ `module_level_changed`, vì trường đó vẫn là `false` khi chỉ một đoạn xử lý trong file bị sửa |
| `unread_changes[]` | File bị thêm, sửa, xoá mà công cụ **không đọc được**: `path`, `change`, `reason` (`unsupported`: loại file chưa hỗ trợ, `syntax_error`: đang lỗi cú pháp, `not_in_sources`: ngoài phần được cấu hình, `too_large`, `unreadable`), `owners` (tính năng sở hữu file). Ảnh hưởng của chúng là **chưa biết**: nói "em chưa đọc được phần này", không kết luận là không ảnh hưởng. `null` nghĩa là ảnh chụp cũ, không có dữ liệu này |
| `summary.touched_direct`, `touched_indirect` | Danh sách `id` tính năng bị đụng |
| `summary.criteria_to_recheck` | Số tiêu chí đang ở trạng thái cần kiểm lại |

Tên file và tên đoạn xử lý trong kết quả là để **bạn** hiểu chuyện gì đã
xảy ra. Khi nói với người dùng, đổi sang lời thường ("phần gửi tin nhắc",
"màn hình danh sách lịch").

## impact

```bash
CBM impact createBooking --json
```

Cho biết nơi nào đang dùng một đoạn xử lý, đọc từ sơ đồ của lần `generate`
gần nhất. `status` là một trong ba:

| `status` | Nghĩa là | Bạn làm gì |
|---|---|---|
| `affected` | Có nơi dùng: `matches[].affected` và `matches[].module_level`. `may_be_incomplete` là `true` thì danh sách có thể chưa đủ | Khi chưa đủ: xem cả `mentions.at`, `through_family` (nơi gọi qua lớp cha) và `open_ends` (hàm trong danh sách còn được dùng ở chỗ chưa nối được, hoặc `from_outside` là `true`: framework có thể gọi nó). Nói "ít nhất N nơi", không nói "chỉ N nơi" |
| `none_found` | Đã tìm trong code của dự án mà chưa thấy nơi gọi | Nói "chưa thấy nơi nào dùng", không nói "an toàn" |
| `unknown` | Chưa biết. Lý do ở `reasons`, chỗ cần xem ở `mentions.at` | Mở những chỗ đó ra đọc. Vẫn chưa rõ thì nói với người dùng là chưa biết |

Nhiều đoạn xử lý trùng tên thì mỗi cái là một mục trong `matches`, kèm file
của nó. `approximate` là `true` khi không có tên nào đúng y như đã gõ và công
cụ dùng tên gần giống duy nhất; hãy kiểm xem đó có phải cái cần hỏi không.

## Cách công cụ xác định "liên quan"

Một tính năng **sở hữu** những file khớp mẫu của nó, và **phụ thuộc** vào
mọi đoạn xử lý mà code của nó gọi tới (kể cả gọi qua nhiều tầng), cùng các
hằng số và lệnh nằm ngoài đoạn xử lý trong những file liên quan. Bằng chứng
của một tiêu chí hết hạn khi bất kỳ phần nào trong số đó thay đổi theo cách
có thể làm đổi cách chạy. Đổi thụt lề, dòng import hay khai báo kiểu thì
không làm hết hạn. Mọi thay đổi khác đều làm hết hạn, kể cả việc một công cụ
định dạng tự ngắt lại dòng: khi không chắc, công cụ chọn yêu cầu kiểm lại.

## Lệnh nào chạy được

Skill được cấp sẵn quyền chạy công cụ này, nên công cụ chỉ nhận những lệnh
đọc dự án, ghi sơ đồ và ảnh chụp vào dự án, và giữ kho tính năng:
`generate`, `features`, `snapshots list`, `snapshot-diff`, `summary`,
`query`, `impact`, `search`. Nó không mở kết nối mạng, không cài gì vào
git và không xoá ảnh chụp. Lệnh khác bị từ chối với mã thoát 2 và dòng
`is not available from the CBM-VIBE skill`. Khi gặp dòng đó, đừng tìm cách
chạy vòng; việc đó nằm ngoài phần skill này làm.

## Những điều công cụ không thấy

Nói rõ với người dùng khi những điểm này có thể ảnh hưởng tới kết luận:

- Màn hình gọi điểm nhận dữ liệu qua địa chỉ (`fetch("/api/...")`). Vì vậy
  file của điểm nhận dữ liệu phải được ghi vào cùng tính năng với màn hình.
- Hai tính năng cùng đọc, ghi một bảng dữ liệu. Sửa cách một bên ghi có thể
  ảnh hưởng bên kia mà công cụ không báo.
- File thuộc loại công cụ không đọc được (`.vue`, `.svelte`, `.php`,
  `.dart`…), trang `.html` khi cấu hình chưa có nguồn `html`, và file đang
  lỗi cú pháp. `features impact` liệt kê những
  file này trong `unread_changes` khi chúng thay đổi.
- Lời gọi qua một đối tượng tạo lúc chạy (`repo = new Repo()`, `repo.save()`).
  Lệnh `impact` chỉ ra những chỗ đó trong `mentions`, còn `features` thì không.
  Công cụ vẫn theo dõi file được import, nên thay đổi ở phần ngoài các đoạn xử lý
  của file đó vẫn được tính.
- Một đoạn xử lý được truyền đi bằng tên (`onClick={save}`) được nối với nơi
  truyền nó đi. Nó đi tiếp tới đâu thì công cụ không dò, nên `impact` ghi rằng
  danh sách có thể còn thiếu.
- File không phải mã nguồn: kiểu dáng (CSS), dữ liệu JSON, hình ảnh.
- Hành vi lúc chạy thật: công cụ đọc code, không chạy ứng dụng. "Có bằng
  chứng" nghĩa là đã có người hoặc bài kiểm thử xác nhận, không phải công cụ
  tự xác nhận.
