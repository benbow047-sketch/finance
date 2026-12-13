from dataclasses import dataclass
from contextlib import closing
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
from threading import Lock
import unicodedata

ZERO = Decimal("0")
CENT = Decimal("0.01")
NUMBER = r"\d+(?:\.\d+)?"
MONEY = r"-?(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}"
LINE_MONEY = r"-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?"
PDFIUM_LOCK = Lock()


def money(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def decimal(text):
    value = Decimal(str(text).strip().replace(",", ""))
    if not value.is_finite():
        raise InvalidOperation
    return value


@dataclass
class Item:
    name: str
    qty: Decimal
    gross: Decimal


@dataclass
class Invoice:
    date: str = ""
    seller: str = ""
    gross: str = ""
    items: tuple = ()
    suggestion: str = ""
    number: str = ""
    key: str | None = None
    page_count: int = 1


@dataclass
class Box:
    x: float
    y: float
    right: float
    height: float
    text: str

    @property
    def cx(self):
        return (self.x + self.right) / 2


def text_boxes(results):
    boxes = []
    for quad, value, _ in results or ():
        xs, ys = zip(*quad)
        text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))
        boxes.append(Box(min(xs), (min(ys) + max(ys)) / 2, max(xs),
                         max(ys) - min(ys), text))
    return boxes


def invoice_images(path, directory):
    from pypdfium2 import PdfDocument, PdfiumError

    try:
        images = []
        with PDFIUM_LOCK, closing(PdfDocument(path)) as document:
            for index in range(len(document)):
                target = directory / f"page-{index + 1}.png"
                with closing(document[index]) as page:
                    scale = 2200 / max(page.get_size())
                    with closing(page.render(scale=scale)) as bitmap:
                        with bitmap.to_pil() as image:
                            image.save(target)
                images.append(target)
    except PdfiumError as error:
        raise ValueError("无法读取此 PDF，请检查文件是否损坏或加密。") from error
    if not images:
        raise ValueError("PDF 中没有可读取的页面。")
    return images


def parse_items(boxes, header, floor):
    name, qty, unit, amount, tax = header
    specification = next((b for b in boxes if b.text == "规格型号"), None)
    name_boundary = (name.right + specification.x) / 2 if specification else qty.x * .62
    details = [b for b in boxes if name.y + name.height * .45 < b.y < floor]
    names = [b for b in details if b.x < name_boundary
             and not re.fullmatch(r"[合计]+", b.text) and re.search(r"\w", b.text)]
    amount_right = amount.right
    if amount.text != "金额":
        amount_right = amount.x + (amount.right - amount.x) * 2 / len(amount.text)
    amount_width = (tax.x - amount.x) * .30
    tax_width = (tax.x - amount.x) * .23
    nets = sorted((b for b in details if re.fullmatch(LINE_MONEY, b.text)
                   and abs(b.right - amount_right) < amount_width), key=lambda b: b.y)
    items = []
    previous_name = None
    for index, net in enumerate(nets):
        row = [b for b in details if abs(b.y - net.y) <= max(5, net.height * .55)]
        name_box = min((b for b in names if b in row),
                       key=lambda b: (b.x, abs(b.y - net.y)), default=None)
        if name_box is None:
            continue
        next_row = nets[index + 1].y if index + 1 < len(nets) else floor
        continuation = [b for b in names if
                        net.y + max(5, net.height * .55) < b.y < next_row - max(5, b.height * .55)
                        and abs(b.x - name_box.x) <= max(6, name_box.height * .65)
                        and not b.text.startswith("*")
                        and b.y - name_box.y < name_box.height * 1.7]
        name_text = "".join(b.text for b in sorted([name_box] + continuation, key=lambda b: b.y))
        name_text = re.sub(r"^\*[^*]+\*", "", name_text)
        if not name_text:
            return []
        tax_box = min((b for b in row if re.fullmatch(LINE_MONEY, b.text)
                       and abs(b.right - tax.right) < tax_width),
                      key=lambda b: abs(b.right - tax.right), default=None)
        if tax_box is None:
            return []
        gross = decimal(net.text) + decimal(tax_box.text)
        numbers = [b for b in row if re.fullmatch(NUMBER, b.text)]
        qbox = min((b for b in numbers if abs(b.right - qty.right) < (unit.x - qty.x) * .43),
                   key=lambda b: abs(b.right - qty.right), default=None)
        if gross < ZERO:
            # Apply a discount only to the preceding line for the same item.
            if qbox or not items or name_text != previous_name or items[-1].gross + gross <= ZERO:
                return []
            item = items[-1]
            items[-1] = Item(item.name, item.qty, item.gross + gross)
            continue
        merged = min((b for b in numbers if abs(b.right - unit.right) < (amount.x - unit.x) * .45),
                     key=lambda b: abs(b.right - unit.right), default=None)
        if qbox and qbox is not merged:
            quantity = decimal(qbox.text)
        elif merged and merged.x < (qty.cx + unit.cx) / 2:
            # OCR sometimes joins the quantity to the adjacent unit price.
            splits = []
            for pos in range(1, len(merged.text)):
                left, right = merged.text[:pos], merged.text[pos:]
                if re.fullmatch(NUMBER, left) and re.fullmatch(NUMBER, right):
                    q, price = decimal(left), decimal(right)
                    if q > 0 and money(q * price) == decimal(net.text):
                        splits.append(q)
            quantity = splits[0] if len(splits) == 1 else ZERO
        else:
            quantity = ZERO
        if quantity == ZERO and merged:
            # A missing quantity can be recovered when the unit price supports an integer count.
            price = decimal(merged.text)
            if price > ZERO:
                count = (decimal(net.text) / price).to_integral_value(rounding=ROUND_HALF_UP)
                if count > ZERO and money(count * price) == decimal(net.text):
                    quantity = count
        if quantity <= ZERO or gross <= ZERO:
            return []
        items.append(Item(name_text, quantity, gross))
        previous_name = name_text
    return items


def gross_on_total_row(boxes, label):
    candidates = sorted(
        (box for box in boxes if abs(box.y - label.y) <= max(5, label.height * .7)
         and (box is label or box.x >= label.x)),
        key=lambda box: box.right, reverse=True)
    for box in candidates:
        match = re.search(MONEY, box.text)
        if match:
            return f"{decimal(match[0]):.2f}"
    return ""


def parse_invoice(results):
    return parse_invoice_boxes(text_boxes(results))


def parse_invoice_boxes(boxes):
    out = Invoice()
    all_text = "\n".join(box.text for box in boxes)
    number = re.search(r"发票号[码碼][:：]?(\d{20}|\d{8})(?!\d)", all_text)
    if number:
        out.number = number[1]
        code = re.search(r"发票代码[:：]?(\d{10,12})(?!\d)", all_text)
        if len(out.number) == 20:
            out.key = out.number
        elif code:
            out.key = f"{code[1]}:{out.number}"
    match = re.search(r"(20\d{2})[年./-](\d{1,2})[月./-](\d{1,2})(?:日|(?=\D|$))",
                      "\n".join(box.text for box in boxes if "开票" in box.text))
    if match:
        try:
            out.date = date(*map(int, match.groups())).isoformat()
        except ValueError:
            pass

    sales = next((b for b in boxes if "销售方信息" in b.text), None)
    names = [b for b in boxes if re.match(r"^(?:销售方)?名称[:：]\S", b.text)]
    if sales:
        names = [b for b in names if b.x >= sales.x and abs(b.y - sales.y) <= sales.height]
        if names:
            out.seller = min(names, key=lambda b: b.x).text.split(":", 1)[-1]
    if not out.seller:
        seller = re.search(r"销售方名称[:：](\S+)", all_text)
        if seller:
            out.seller = seller.group(1)

    total_labels = [b for b in boxes if "价税合计" in b.text or "小写" in b.text]
    for row in reversed(total_labels):
        out.gross = gross_on_total_row(boxes, row)
        if out.gross:
            break

    header_labels = ("项目名称", "数量", "单价", "金额", "税额")
    header = [next((b for b in boxes if b.text == text or
                    (text == "金额" and b.text.startswith("金额税率"))), None)
              for text in header_labels]
    if any(b is None for b in header) or not total_labels:
        return out
    floor = min(b.y for b in total_labels)
    items = parse_items(boxes, header, floor)
    if not out.gross or not items or sum((item.gross for item in items), ZERO) != decimal(out.gross):
        return out
    out.items = tuple(items)
    electronic = r"电子元件|电子器件|电阻|电容|电感|芯片|二极管|三极管|连接器|晶振|集成电路|电路板|光耦|稳压器"
    mechanical = r"机械零件|机械配件|螺[丝栓钉母]|垫[片圈]|轴承|齿轮|铰链|轴套|弹簧|联轴器|紧固件"
    goods = [item for item in items if not re.fullmatch(r"(?:配送|快递|运输|物流)费|运费", item.name)]
    if len(goods) >= 3:
        for pattern, category in [(electronic, "电子元件"), (mechanical, "机械零件")]:
            if all(re.search(pattern, item.name) for item in goods):
                out.suggestion = category
                break
    return out


ITEM_PREFIX = re.compile(r"^\*([^*]+)\*(.+)")
FREIGHT = re.compile(r"(?:配送|快递|运输|物流)费|运费")
PAGED_GROUPS = (
    (re.compile(r"电子元件|电子器件|微电子组件|半导体|电阻|电容|电感|芯片|二极管|三极管"
                r"|连接器|晶振|集成电路|电路板|光耦|稳压器|场效应管|浪涌保护器"), "电子元件"),
    (re.compile(r"机械零件|机械配件|螺[丝栓钉母]|垫[片圈]|轴承|齿轮|铰链|轴套|弹簧|联轴器|紧固件"), "机械零件"),
)


def paged_item_names(boxes):
    heading = next((box for box in boxes if box.text == "项目名称"), None)
    amount = next((box for box in boxes if box.text == "金额" or box.text.startswith("金额税率")), None)
    tax = next((box for box in boxes if box.text == "税额"), None)
    spec = next((box for box in boxes if box.text == "规格型号"), None)
    quantity = next((box for box in boxes if box.text == "数量"), None)
    if not (heading and amount and tax and (spec or quantity)):
        return None
    boundary = (heading.right + spec.x) / 2 if spec else quantity.x * .62
    floor = min((box.y for box in boxes if "价税合计" in box.text or
                 (box.x < boundary and box.text in {"小", "合", "小计", "合计"})), default=float("inf"))
    details = [box for box in boxes if heading.y + heading.height * .45 < box.y < floor]
    names = [box for box in details if box.x < boundary and re.search(r"[\u3400-\u9fff]", box.text)]
    item_names = [box.text for box in names if ITEM_PREFIX.match(box.text)]
    amount_right = (amount.right if amount.text == "金额"
                    else amount.x + (amount.right - amount.x) * 2 / len(amount.text))
    tolerance = (tax.x - amount.x) * .30
    prices = [box for box in details if re.fullmatch(LINE_MONEY, box.text)
              and abs(box.right - amount_right) < tolerance]
    for price in prices:
        aligned = [box for box in names if abs(box.y - price.y) <= max(5, price.height * .55)]
        if not aligned:
            return None
        if not any(ITEM_PREFIX.match(box.text) for box in aligned):
            item_names.append(min(aligned, key=lambda box: box.x).text)
    return item_names


def paged_suggestion(page_boxes):
    names = []
    for boxes in page_boxes:
        page_names = paged_item_names(boxes)
        if page_names is None:
            return ""
        for text in page_names:
            prefix = ITEM_PREFIX.match(text)
            name = prefix[2] if prefix else text
            if not FREIGHT.fullmatch(name):
                names.append(text)
    if len(names) >= 3:
        return next((category for pattern, category in PAGED_GROUPS
                     if all(pattern.search(name) for name in names)), "")
    return ""


def parse_invoice_pages(results):
    page_boxes = [text_boxes(raw) for raw in results]
    first, *rest = [parse_invoice_boxes(boxes) for boxes in page_boxes]
    if not rest:
        return first
    pages = [first, *rest]
    keys = {page.key for page in pages if page.key}
    if len(keys) > 1:
        raise ValueError("此 PDF 中有不同票号，请按发票拆开后再导入。")
    if len(keys) != 1 or any(not page.key for page in pages):
        raise ValueError("未能确认所有页面属于同一张发票，请核对原件后补录。")
    dates = {page.date for page in pages if page.date}
    sellers = {page.seller for page in pages if page.seller}
    if len(dates) > 1 or len(sellers) > 1:
        raise ValueError("多页发票的开票日期或供货单位识别结果不一致，请核对原件。")
    totals = {amount for boxes in page_boxes for label in boxes if label.text.startswith("价税合计")
              if (amount := gross_on_total_row(boxes, label))}
    if len(totals) > 1:
        raise ValueError("多页发票出现不同的价税合计，请核对原件。")
    gross = next(iter(totals), "")
    suggestion = paged_suggestion(page_boxes) if gross and decimal(gross) > ZERO else ""
    items = (Item(suggestion, Decimal(1), decimal(gross)),) if suggestion else ()
    return Invoice(date=next(iter(dates), ""), seller=next(iter(sellers), ""), gross=gross,
                   items=items, suggestion=suggestion, number=first.number, key=first.key,
                   page_count=len(pages))
