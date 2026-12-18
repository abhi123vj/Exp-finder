"""Turn a raw email into plain metadata and searchable text."""

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime

from html.parser import HTMLParser


@dataclass
class ParsedEmail:
    date: str  # ISO 8601, UTC
    sender_name: str
    sender_email: str
    subject: str
    text: str


class _TextExtractor(HTMLParser):
    SKIP = {"script", "style"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip_depth += 1
        self.parts.append(" ")  # keep table cells / blocks apart

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip_depth:
            self._skip_depth -= 1
        self.parts.append(" ")

    def handle_data(self, data):
        if not self._skip_depth:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    extractor = _TextExtractor()
    extractor.feed(html)
    extractor.close()
    return "".join(extractor.parts)


def normalize(text: str) -> str:
    text = text.replace("\xa0", " ").replace("\u200b", "")
    return re.sub(r"\s+", " ", text).strip()


def _part_text(part) -> str:
    try:
        return part.get_content()
    except (LookupError, ValueError, AssertionError):
        payload = part.get_payload(decode=True) or b""
        return payload.decode("utf-8", errors="replace")


def message_text(msg: EmailMessage) -> str:
    """Prefer the HTML body (banks put the real data there), else plain text."""
    plain, html = [], []
    for part in msg.walk():
        if part.is_multipart() or part.get_content_disposition() == "attachment":
            continue
        ctype = part.get_content_type()
        if ctype == "text/plain":
            plain.append(_part_text(part))
        elif ctype == "text/html":
            html.append(_part_text(part))
    if html:
        return normalize(" ".join(html_to_text(h) for h in html))
    return normalize(" ".join(plain))


def parse_date(value: str | None) -> str:
    try:
        dt = parsedate_to_datetime(value) if value else None
    except (TypeError, ValueError):
        dt = None
    if dt is None:
        dt = datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def parse_message(msg: EmailMessage) -> ParsedEmail:
    name, addr = parseaddr(str(msg.get("From", "")))
    return ParsedEmail(
        date=parse_date(msg.get("Date")),
        sender_name=name,
        sender_email=addr.lower(),
        subject=normalize(str(msg.get("Subject", ""))),
        text=message_text(msg),
    )
