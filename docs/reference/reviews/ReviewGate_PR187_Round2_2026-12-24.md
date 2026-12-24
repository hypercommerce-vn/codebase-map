<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# Review Gate: PR #187 Round 2

- Ngày: 2026-12-24
- PR: https://github.com/hypercommerce-vn/codebase-map/pull/187, head `42621a2`
- Reviewer: CTO, chính người của vòng 1 (biết điểm và lỗi của vòng đó)

## Tester: PASS

1.370 test qua, 8 bỏ qua; lint đạt; CI 9/9. Phép so mới: mọi trường parser ghi cho 20.686 tệp. 30 tệp khác `main`, đều là cải thiện. Phép so ở vòng 1 chỉ nhìn tên, dòng và lời gọi nên không thấy lỗi `_WORD`.

## CTO: 92/100, không chặn (A 23 · B 23 · C 23 · D 13 · E 10)

| # | Mức | Vấn đề |
|---|---|---|
| 1 | nên sửa | Parser đã đọc đúng template lồng, còn phần tìm chỗ nhắc tên trong `mentions.py` thì chưa: `//`, `/*` hay dấu nháy trong template bên trong che mất chỗ dùng phía sau. Ba ca từ `affected` (đúng nhờ may) thành `none_found` sai |
| 2 | nhỏ | `save({ a: { b: x = 1, c() {` lại bị nhận là phương thức, như `main` |

Hai lỗi của vòng 1 đã hết.

## Verdict

⚠️ **92%**, chưa phải vòng cuối. Phát hiện 1 có dạng nguy hiểm nhất (`none_found` nghĩa là "cứ sửa đi") nên được sửa ngay ở `9a759e5`, rồi chạy vòng 3.

Phạm vi thật của phát hiện 1 rộng hơn ba ca: trong 257 ca dựng cùng kiểu, bản `830c2a9` trả `none_found` sai ở 137 ca. Từ `9a759e5`, cả 257 ca ra `unknown`.
