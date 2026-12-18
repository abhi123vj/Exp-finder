"""Download PDF attachments of stored emails and turn them into text."""

import re
from collections import defaultdict
from dataclasses import dataclass
from email.message import EmailMessage
from pathlib import Path

from .config import Account
from .gmail_client import GmailClient
from .pdf import extract_text


@dataclass
class PdfResult:
    account: str
    date: str
    subject: str
    path: Path
    opened: bool


def pdf_parts(msg: EmailMessage) -> list[tuple[str, bytes]]:
    found = []
    for part in msg.walk():
        name = part.get_filename() or ""
        if part.get_content_type() == "application/pdf" or name.lower().endswith(".pdf"):
            payload = part.get_payload(decode=True)
            if payload:
                found.append((name or "attachment.pdf", payload))
    return found


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name)[:80]


def download_and_read(rows, accounts: list[Account], out_dir: Path, passwords: list[str],
                      on_progress=None) -> list[PdfResult]:
    """rows: stored emails (account, msgid, date, subject). Writes <pdf> and <pdf>.txt."""
    by_account = defaultdict(list)
    for row in rows:
        by_account[row["account"]].append(row)
    lookup = {a.email: a for a in accounts}
    results: list[PdfResult] = []
    for email_addr, items in by_account.items():
        account = lookup.get(email_addr)
        if account is None:
            continue
        folder = out_dir / _safe(email_addr)
        folder.mkdir(parents=True, exist_ok=True)
        with GmailClient(account) as client:
            for row in items:
                prefix = f"{row['date'][:10]}_{row['msgid']}_"
                existing = sorted(folder.glob(prefix + "*.pdf"))
                if not existing:
                    msg = client.fetch_by_msgid(row["msgid"])
                    for i, (name, data) in enumerate(pdf_parts(msg) if msg else []):
                        path = folder / f"{prefix}{i}_{_safe(name)}"
                        if not path.suffix.lower() == ".pdf":
                            path = path.with_suffix(".pdf")
                        path.write_bytes(data)
                        existing.append(path)
                for path in existing:
                    txt = path.with_suffix(".txt")
                    if not txt.exists():
                        text, _ = extract_text(path, passwords)
                        if text:
                            txt.write_text(text)
                    results.append(PdfResult(email_addr, row["date"], row["subject"], path, txt.exists()))
                if on_progress:
                    on_progress()
    return results
