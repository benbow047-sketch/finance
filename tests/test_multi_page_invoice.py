from decimal import Decimal
import unittest

from invoice import Item, parse_invoice_pages


def page(number, items, *, subtotal="", total=""):
    def raw_box(x, y, text):
        right = x + 10 * len(text)
        return ((x, y), (right, y), (right, y + 12), (x, y + 12)), text, .99

    output = [
        raw_box(10, 10, "发票号码:" + number), raw_box(10, 30, "开票日期:2026年11月29日"),
        raw_box(10, 50, "销售方名称:示例公司"), raw_box(10, 80, "项目名称"),
        raw_box(230, 80, "规格型号"), raw_box(350, 80, "数量"), raw_box(440, 80, "单价"),
        raw_box(525, 80, "金额"), raw_box(690, 80, "税额"),
    ]
    for y, name in enumerate(items, 5):
        output.append(raw_box(10, y * 20, name))
    if subtotal:
        output.extend([raw_box(10, 200, "小计"), raw_box(510, 200, subtotal)])
    if total:
        output.extend([raw_box(10, 220, "价税合计(大写)"), raw_box(580, 220, "小写¥" + total)])
    return output


class MultiPageInvoiceTests(unittest.TestCase):
    key = "26880000000000000301"

    def test_same_invoice_uses_grand_total_and_groups_electronics_with_freight(self):
        first = page(self.key, ["*电子元件*电阻", "*半导体*场效应管", "*电子元件*电容"], subtotal="204.80")
        last = page(self.key, ["*电子元件*配送费"], subtotal="48.00", total="252.80")
        result = parse_invoice_pages([first, last])
        self.assertEqual(result.page_count, 2)
        self.assertEqual((result.number, result.date, result.seller), (self.key, "2026-11-29", "示例公司"))
        self.assertEqual(result.gross, "252.80")
        self.assertEqual(result.suggestion, "电子元件")
        self.assertEqual(result.items, (Item("电子元件", Decimal(1), Decimal("252.80")),))

    def test_rejects_unverified_identity_or_conflicting_grand_totals(self):
        first = page(self.key, ["*电子元件*电容"], total="40.00")
        with self.assertRaisesRegex(ValueError, "不同票号"):
            parse_invoice_pages([first, page("26880000000000000302", [], total="40.00")])
        with self.assertRaisesRegex(ValueError, "未能确认"):
            parse_invoice_pages([first, page("", [], total="40.00")])
        with self.assertRaisesRegex(ValueError, "不同的价税合计"):
            parse_invoice_pages([first, page(self.key, [], total="40.01")])

    def test_no_subtotal_as_grand_total_and_no_guess_for_mixed_goods(self):
        first = page(self.key, ["*电子元件*电阻", "*半导体*芯片", "*机械零件*垫片"], subtotal="200.00")
        last = page(self.key, ["*电子元件*配送费"], subtotal="10.00")
        partial = parse_invoice_pages([first, last])
        self.assertEqual(partial.gross, "")
        self.assertFalse(partial.items)
        with_total = parse_invoice_pages([first, page(self.key, ["*电子元件*配送费"], total="210.00")])
        self.assertEqual(with_total.gross, "210.00")
        self.assertEqual(with_total.suggestion, "")
        self.assertFalse(with_total.items)
