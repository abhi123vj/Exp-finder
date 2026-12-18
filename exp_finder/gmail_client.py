"""Read-only Gmail access over IMAP.

The mailbox is opened with EXAMINE (readonly) and bodies are fetched with
BODY.PEEK, so scanning never marks mail as read or changes anything.
"""

import email
import imaplib
import re
from collections.abc import Iterator
from email.message import EmailMessage
from email.policy import default

from .config import Account

IMAP_HOST = "imap.gmail.com"

SEARCH_TERMS = [
    "EMI",
    '"loan account"',
    '"loan a/c"',
    "instalment",
    "installment",
    '"loan repayment"',
    '"equated monthly"',
    "NACH",
    '"auto debit"',
    '"loan statement"',
    '"outstanding principal"',
    '"principal outstanding"',
    '"personal loan"',
    "PLCC",
]

SUBSCRIPTION_TERMS = [
    "subscription",
    "renewal",
    "renewed",
    '"auto-renew"',
    '"auto renew"',
    "autopay",
    '"auto pay"',
    "mandate",
    '"standing instruction"',
    '"recurring payment"',
    "membership",
    '"billing period"',
    '"next billing"',
    '"payment receipt"',
    '"your receipt"',
    "invoice",
    "Netflix",
    "Spotify",
    '"YouTube Premium"',
    '"Google One"',
    '"Google Play"',
    "iCloud",
    '"Apple Music"',
    '"Amazon Prime"',
    "Hotstar",
    "JioCinema",
    "SonyLIV",
    "ZEE5",
    "ChatGPT",
    "OpenAI",
    "Anthropic",
    '"Microsoft 365"',
    '"LinkedIn Premium"',
    '"Swiggy One"',
    '"Zomato Gold"',
    "Adobe",
    "Canva",
    "Notion",
    "GitHub",
    "broadband",
    "postpaid",
    "recharge",
]

CARD_TERMS = [
    '"credit card statement"',
    '"card statement"',
    '"statement for"',
    '"total amount due"',
    '"minimum amount due"',
    '"minimum due"',
    '"payment due date"',
    '"bill payment"',
    '"credit card bill"',
    '"smart statement"',
]

TOPICS = {"loans": SEARCH_TERMS, "subscriptions": SUBSCRIPTION_TERMS, "cards": CARD_TERMS}


def build_query(days: int, topics: tuple[str, ...] = ("loans",)) -> str:
    """Gmail search syntax, run server-side through the X-GM-RAW extension."""
    terms = [t for topic in topics for t in TOPICS[topic]]
    return f"newer_than:{days}d ({' OR '.join(terms)}) -category:social"


def _imap_quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


class GmailClient:
    def __init__(self, account: Account):
        self.account = account
        self.conn: imaplib.IMAP4_SSL | None = None

    def __enter__(self) -> "GmailClient":
        self.conn = imaplib.IMAP4_SSL(IMAP_HOST)
        self.conn.login(self.account.email, self.account.app_password)
        self._select_all_mail()
        return self

    def __exit__(self, *exc) -> None:
        if self.conn is None:
            return
        try:
            self.conn.close()
        except imaplib.IMAP4.error:
            pass
        try:
            self.conn.logout()
        except (imaplib.IMAP4.error, OSError):
            pass

    def _select_all_mail(self) -> None:
        """Select the 'All Mail' folder (its name varies with language), read-only."""
        assert self.conn is not None
        name = "INBOX"
        _, boxes = self.conn.list()
        for raw in boxes or []:
            line = raw.decode(errors="replace") if isinstance(raw, bytes) else str(raw)
            if "\\All" in line:
                match = re.search(r'"([^"]+)"\s*$', line) or re.search(r"(\S+)\s*$", line)
                if match:
                    name = match.group(1)
                break
        typ, data = self.conn.select(_imap_quote(name), readonly=True)
        if typ != "OK":
            raise RuntimeError(f"Could not open mailbox {name!r}: {data}")

    def search(self, query: str) -> list[bytes]:
        assert self.conn is not None
        typ, data = self.conn.uid("SEARCH", "X-GM-RAW", _imap_quote(query))
        if typ != "OK" or not data or not data[0]:
            return []
        return data[0].split()

    def message_ids(self, uids: list[bytes], batch: int = 200) -> dict[bytes, str]:
        """Map IMAP UID -> Gmail's permanent message id (cheap, no bodies)."""
        assert self.conn is not None
        result: dict[bytes, str] = {}
        for i in range(0, len(uids), batch):
            chunk = b",".join(uids[i : i + batch])
            _, data = self.conn.uid("FETCH", chunk, "(X-GM-MSGID)")
            for item in data or []:
                line = item[0] if isinstance(item, tuple) else item
                if not isinstance(line, bytes):
                    continue
                uid = re.search(rb"UID (\d+)", line)
                msgid = re.search(rb"X-GM-MSGID (\d+)", line)
                if uid and msgid:
                    result[uid.group(1)] = msgid.group(1).decode()
        return result

    def fetch_by_msgid(self, msgid: str) -> EmailMessage | None:
        """Fetch one message by Gmail's permanent id (as stored in the database)."""
        assert self.conn is not None
        if not msgid.isdigit():
            return None
        typ, data = self.conn.uid("SEARCH", "X-GM-MSGID", msgid)
        uids = data[0].split() if typ == "OK" and data and data[0] else []
        for _, msg in self.fetch(uids[:1]):
            return msg
        return None

    def fetch(self, uids: list[bytes], batch: int = 25) -> Iterator[tuple[str, EmailMessage]]:
        """Yield (gmail message id, parsed message) without marking anything read."""
        assert self.conn is not None
        for i in range(0, len(uids), batch):
            chunk = b",".join(uids[i : i + batch])
            _, data = self.conn.uid("FETCH", chunk, "(X-GM-MSGID BODY.PEEK[])")
            for item in data or []:
                if not isinstance(item, tuple) or len(item) < 2:
                    continue
                meta, raw = item[0], item[1]
                msg = email.message_from_bytes(raw, policy=default)
                match = re.search(rb"X-GM-MSGID (\d+)", meta)
                msgid = match.group(1).decode() if match else str(msg.get("Message-ID", ""))
                yield msgid, msg  # type: ignore[misc]
