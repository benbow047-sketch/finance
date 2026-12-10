from contextlib import closing, contextmanager
from decimal import InvalidOperation
from pathlib import Path
import sqlite3

from invoice import decimal, money


def amount_cents(value):
    try:
        amount = decimal(value)
        if money(amount) == amount and abs(amount) < 10**13:
            return int(amount * 100)
    except InvalidOperation:
        pass
    return None


def amount_text(cents):
    return "" if cents is None else f"{decimal(cents) / 100:,.2f}"


def status(row):
    if row["word"]:
        return "已出单"
    return "已核对" if row["confirmed"] else "待核对"


class Ledger:
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def database(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("""CREATE TABLE IF NOT EXISTS invoices(
                digest TEXT PRIMARY KEY, invoice_key TEXT UNIQUE, number TEXT NOT NULL,
                day TEXT NOT NULL, project TEXT NOT NULL, person TEXT NOT NULL,
                reference TEXT NOT NULL, seller TEXT NOT NULL, cents INTEGER,
                confirmed INTEGER NOT NULL DEFAULT 0, pdf TEXT NOT NULL, word TEXT
            )""")
            yield db

    def register(self, digest, data, project, person, reference, pdf):
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT * FROM invoices WHERE invoice_key = ? AND digest <> ?",
                (data.key, digest),
            ).fetchone()
            if existing:
                return existing, True
            already_registered = db.execute(
                "SELECT 1 FROM invoices WHERE digest = ?", (digest,),
            ).fetchone() is not None
            db.execute(
                """INSERT INTO invoices(digest, invoice_key, number, day, project, person,
                       reference, seller, cents, pdf)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(digest) DO UPDATE SET
                     invoice_key = COALESCE(invoices.invoice_key, excluded.invoice_key),
                     number = COALESCE(NULLIF(invoices.number, ''), excluded.number),
                     day = CASE WHEN invoices.confirmed = 0 AND excluded.day <> '' THEN excluded.day ELSE invoices.day END,
                     seller = CASE WHEN invoices.confirmed = 0 AND excluded.seller <> '' THEN excluded.seller ELSE invoices.seller END,
                     cents = CASE WHEN invoices.confirmed = 0 THEN COALESCE(excluded.cents, invoices.cents) ELSE invoices.cents END,
                     pdf = excluded.pdf""",
                (digest, data.key, data.number, data.date, project, person, reference,
                 data.seller, amount_cents(data.gross), str(pdf)),
            )
            return db.execute("SELECT * FROM invoices WHERE digest = ?", (digest,)).fetchone(), already_registered

    def update_pdf(self, digest, pdf):
        with self.database() as db:
            db.execute("UPDATE invoices SET pdf = ? WHERE digest = ?", (str(pdf), digest))

    def confirm(self, digest, day, project, person, reference, seller, cents, pdf, word=None):
        with self.database() as db:
            cursor = db.execute("""UPDATE invoices SET day=?, project=?, person=?, reference=?, seller=?,
                       cents=?, pdf=?, confirmed=1, word=COALESCE(?, word) WHERE digest=?""",
                       (day, project, person, reference, seller, cents, str(pdf),
                        str(word) if word else None, digest))
            if not cursor.rowcount:
                raise sqlite3.IntegrityError("此发票已从台账移除，请重新导入。")

    def remove(self, digests):
        with self.database() as db:
            return db.executemany("DELETE FROM invoices WHERE digest=?", ((item,) for item in digests)).rowcount

    def rows(self):
        with self.database() as db:
            return db.execute("SELECT * FROM invoices ORDER BY day DESC, rowid DESC").fetchall()
