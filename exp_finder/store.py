"""SQLite storage. Keeps email text so extraction can be re-run offline (`reparse`)."""

import sqlite3
from contextlib import contextmanager
from dataclasses import asdict, fields
from pathlib import Path

from .extractor import Extraction

COLUMN_TYPES = {
    "lender": "TEXT", "loan_ref": "TEXT", "card_ref": "TEXT", "kind": "TEXT", "emi": "REAL",
    "principal": "REAL", "rate": "REAL", "tenure": "INTEGER", "first_emi": "TEXT",
    "outstanding": "REAL", "due": "TEXT", "remaining": "INTEGER",
}
EXTRACTED = [f.name for f in fields(Extraction)]
assert set(EXTRACTED) == set(COLUMN_TYPES), "keep COLUMN_TYPES in step with Extraction"

SCHEMA = """
CREATE TABLE IF NOT EXISTS emails (
    account      TEXT NOT NULL,
    msgid        TEXT NOT NULL,
    date         TEXT NOT NULL,
    sender_name  TEXT,
    sender_email TEXT,
    subject      TEXT,
    text         TEXT,
    PRIMARY KEY (account, msgid)
);
"""

TEXT_LIMIT = 30_000


def _migrate(conn: sqlite3.Connection) -> None:
    """Add any extraction column a newer version introduced."""
    existing = {row[1] for row in conn.execute("PRAGMA table_info(emails)")}
    for name, sql_type in COLUMN_TYPES.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE emails ADD COLUMN {name} {sql_type}")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_emails_kind ON emails(kind)")


@contextmanager
def connect(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    _migrate(conn)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def known_ids(conn: sqlite3.Connection, account: str) -> set[str]:
    return {row[0] for row in conn.execute("SELECT msgid FROM emails WHERE account = ?", (account,))}


def save(conn, account: str, msgid: str, parsed, ex: Extraction) -> None:
    cols = ["account", "msgid", "date", "sender_name", "sender_email", "subject", "text", *EXTRACTED]
    values = [account, msgid, parsed.date, parsed.sender_name, parsed.sender_email, parsed.subject,
              parsed.text[:TEXT_LIMIT], *asdict(ex).values()]
    conn.execute(
        f"INSERT OR REPLACE INTO emails ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", values
    )


def update_extraction(conn, account: str, msgid: str, ex: Extraction) -> None:
    sets = ", ".join(f"{name} = ?" for name in EXTRACTED)
    conn.execute(f"UPDATE emails SET {sets} WHERE account = ? AND msgid = ?",
                 [*asdict(ex).values(), account, msgid])
