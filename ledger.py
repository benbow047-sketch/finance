from contextlib import closing, contextmanager
from datetime import datetime
from decimal import InvalidOperation
from pathlib import Path
import sqlite3

from archive import digest_file
from forms import stored_invoice_id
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
                confirmed INTEGER NOT NULL DEFAULT 0, pdf TEXT NOT NULL, word TEXT, owned_pdf TEXT,
                processed_at TEXT, batch_number INTEGER, pdf_printed_at TEXT, word_printed_at TEXT
            )""")
            columns = {column["name"] for column in db.execute("PRAGMA table_info(invoices)")}
            for name, kind in (("owned_pdf", "TEXT"), ("processed_at", "TEXT"), ("batch_number", "INTEGER"),
                               ("pdf_printed_at", "TEXT"), ("word_printed_at", "TEXT")):
                if name in columns:
                    continue
                try:
                    db.execute(f"ALTER TABLE invoices ADD COLUMN {name} {kind}")
                except sqlite3.OperationalError:
                    if name not in {column["name"] for column in db.execute("PRAGMA table_info(invoices)")}:
                        raise
            yield db

    def register(self, digest, data, project, person, reference, pdf, *,
                 keep_existing_pdf=False, owned_pdf=None, batch_number=None):
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT * FROM invoices WHERE invoice_key = ? AND digest <> ?",
                (data.key, digest),
            ).fetchone()
            if existing:
                if batch_number is not None:
                    existing = db.execute("UPDATE invoices SET batch_number=? WHERE digest=? RETURNING *",
                                          (batch_number, existing["digest"])).fetchone()
                return existing, True
            previous = db.execute("SELECT pdf FROM invoices WHERE digest = ?", (digest,)).fetchone()
            if keep_existing_pdf and previous and Path(previous["pdf"]).is_file():
                pdf = previous["pdf"]
            db.execute(
                """INSERT INTO invoices(digest, invoice_key, number, day, project, person,
                       reference, seller, cents, pdf, owned_pdf, batch_number)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(digest) DO UPDATE SET
                     invoice_key = COALESCE(invoices.invoice_key, excluded.invoice_key),
                     number = COALESCE(NULLIF(invoices.number, ''), excluded.number),
                     day = CASE WHEN invoices.confirmed = 0 AND excluded.day <> '' THEN excluded.day ELSE invoices.day END,
                     seller = CASE WHEN invoices.confirmed = 0 AND excluded.seller <> '' THEN excluded.seller ELSE invoices.seller END,
                     cents = CASE WHEN invoices.confirmed = 0 THEN COALESCE(excluded.cents, invoices.cents) ELSE invoices.cents END,
                     pdf = excluded.pdf,
                     owned_pdf = COALESCE(excluded.owned_pdf, invoices.owned_pdf),
                     batch_number = COALESCE(excluded.batch_number, invoices.batch_number)""",
                (digest, data.key, data.number, data.date, project, person, reference,
                 data.seller, amount_cents(data.gross), str(pdf), str(owned_pdf) if owned_pdf else None, batch_number),
            )
            return db.execute("SELECT * FROM invoices WHERE digest = ?", (digest,)).fetchone(), previous is not None

    def record_print_submissions(self, column, digests):
        field = {"pdf": "pdf_printed_at", "word": "word_printed_at"}[column]
        timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
        with self.database() as db:
            db.executemany(f"UPDATE invoices SET {field}=? WHERE digest=?",
                           ((timestamp, digest) for digest in digests))

    def update_pdf(self, digest, pdf, owned_pdf=None):
        with self.database() as db:
            db.execute("UPDATE invoices SET pdf=?, owned_pdf=? WHERE digest=?",
                       (str(pdf), str(owned_pdf) if owned_pdf else None, digest))

    def contains(self, digest):
        with self.database() as db:
            return db.execute("SELECT 1 FROM invoices WHERE digest = ?", (digest,)).fetchone() is not None

    def confirm(self, digest, day, project, person, reference, seller, cents, pdf, word=None):
        with self.database() as db:
            processed_at = datetime.now().astimezone().isoformat(timespec="seconds")
            cursor = db.execute("""UPDATE invoices SET day=?, project=?, person=?, reference=?, seller=?,
                       cents=?, pdf=?, confirmed=1, word=COALESCE(?, word), processed_at=? WHERE digest=?""",
                       (day, project, person, reference, seller, cents, str(pdf),
                        str(word) if word else None, processed_at, digest))
            if not cursor.rowcount:
                raise sqlite3.IntegrityError("此发票已从台账移除，请重新导入。")

    def remove(self, digests):
        with self.database() as db:
            return db.executemany("DELETE FROM invoices WHERE digest=?", ((item,) for item in digests)).rowcount

    def remove_with_files(self, digests):
        removed, failures = set(), []
        deleted = preserved = 0
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            for digest in digests:
                row = db.execute("SELECT * FROM invoices WHERE digest=?", (digest,)).fetchone()
                if row is None:
                    continue
                paths = []
                pdf = Path(row["owned_pdf"]) if row["owned_pdf"] else None
                linked_pdf = Path(row["pdf"]) if row["pdf"] else None
                try:
                    if pdf and pdf.exists():
                        if pdf.suffix.lower() == ".pdf" and not pdf.is_symlink() and digest_file(pdf) == digest:
                            paths.append(pdf)
                        else:
                            preserved += 1
                    if linked_pdf and linked_pdf != pdf and linked_pdf.exists():
                        preserved += 1
                    if row["word"]:
                        word = Path(row["word"])
                        if word.exists():
                            if (word.suffix.lower() == ".docx" and not word.is_symlink()
                                    and stored_invoice_id(word) == f"urn:sha256:{digest}"):
                                paths.append(word)
                            else:
                                preserved += 1
                    for path in paths:
                        path.unlink()
                        deleted += 1
                except OSError as error:
                    failures.append(str(error))
                    continue
                db.execute("DELETE FROM invoices WHERE digest=?", (digest,))
                removed.add(digest)
        return removed, deleted, preserved, failures

    def rows(self, *, issued_only=False):
        issued_filter = "WHERE word IS NOT NULL AND word <> ''" if issued_only else ""
        with self.database() as db:
            return db.execute(f"SELECT * FROM invoices {issued_filter} ORDER BY day DESC, rowid DESC").fetchall()

    def recent_projects(self, limit):
        with self.database() as db:
            return [row["project"] for row in db.execute(
                """SELECT TRIM(project) AS project FROM invoices WHERE TRIM(project) <> ''
                   GROUP BY TRIM(project) ORDER BY MAX(rowid) DESC LIMIT ?""", (limit,),
            )]
