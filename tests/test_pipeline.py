"""End-to-end with a fake IMAP server: search -> fetch -> parse -> store -> report."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from email.message import EmailMessage

from exp_finder import gmail_client, store
from exp_finder.config import Account
from exp_finder.extractor import extract
from exp_finder.parser import parse_message
from exp_finder.report import load_loans, monthly_total


def make_mail(sender, subject, html, date):
    msg = EmailMessage()
    msg["From"] = sender
    msg["Subject"] = subject
    msg["Date"] = date
    msg.set_content("See HTML version")
    msg.add_alternative(html, subtype="html")
    return msg.as_bytes()


class FakeIMAP:
    def __init__(self, mails):
        self.mails = mails  # uid(bytes) -> (msgid, raw)
        self.readonly = None

    def login(self, user, pw):
        return "OK", [b"ok"]

    def list(self):
        return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren \\All) "/" "[Gmail]/All Mail"']

    def select(self, name, readonly=False):
        assert name == '"[Gmail]/All Mail"'
        self.readonly = readonly
        return "OK", [b"2"]

    def uid(self, command, *args):
        if command == "SEARCH":
            assert args[0] == "X-GM-RAW"
            return "OK", [b" ".join(self.mails)]
        uids = args[0].split(b",")
        if args[1] == "(X-GM-MSGID)":
            return "OK", [b"%d (X-GM-MSGID %s UID %s)" % (i, self.mails[u][0].encode(), u) for i, u in enumerate(uids)]
        assert "BODY.PEEK[]" in args[1], "must not mark mail as read"
        out = []
        for i, u in enumerate(uids):
            msgid, raw = self.mails[u]
            out.append((b"%d (UID %s X-GM-MSGID %s BODY[] {%d}" % (i, u, msgid.encode(), len(raw)), raw))
            out.append(b")")
        return "OK", out

    def close(self):
        pass

    def logout(self):
        pass


class PipelineTests(unittest.TestCase):
    def test_pipeline(self):
        from datetime import datetime, timedelta, timezone
        from email.utils import format_datetime

        recent = format_datetime(datetime.now(timezone.utc) - timedelta(days=3))
        older = format_datetime(datetime.now(timezone.utc) - timedelta(days=33))
        mails = {
            b"11": ("1001", make_mail("HDFC Bank <alerts@hdfcbank.net>", "EMI due",
                                      "<table><tr><td>Loan A/c No</td><td>XXXX7890</td></tr>"
                                      "<tr><td>EMI Amount</td><td>&#8377; 12,345</td></tr></table>", older)),
            b"12": ("1002", make_mail("HDFC Bank <alerts@hdfcbank.net>", "EMI due",
                                      "<p>Loan A/c No XXXX7890 EMI Amount Rs. 12,345 "
                                      "Principal Outstanding Rs. 3,00,000</p>", recent)),
            b"13": ("1003", make_mail("Bajaj Finserv <noreply@bajajfinserv.in>", "Payment received",
                                      "<p>We received Rs 4,000 towards your EMI for loan account 55551234.</p>", recent)),
            b"14": ("1004", make_mail("Offers <x@promo.com>", "Pre-approved loan",
                                      "<p>Pre-approved loan! EMI of Rs 999. Apply now</p>", recent)),
        }
        fake = FakeIMAP(mails)
    
        account = Account("test", "me@gmail.com", "pw")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.object(gmail_client.imaplib, "IMAP4_SSL", lambda host: fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        with store.connect(Path(tmp.name) / "t.db") as conn:
            with gmail_client.GmailClient(account) as client:
                assert fake.readonly is True
                uids = client.search(gmail_client.build_query(30))
                ids = client.message_ids(uids)
                assert ids[b"12"] == "1002"
                for msgid, msg in client.fetch(uids):
                    p = parse_message(msg)
                    store.save(conn, account.email, msgid, p, extract(p.sender_name, p.sender_email, p.subject, p.text))
            assert store.known_ids(conn, account.email) == {"1001", "1002", "1003", "1004"}
            loans = load_loans(conn)

        by_lender = {l.lender: l for l in loans}
        assert set(by_lender) == {"HDFC Bank", "Bajaj Finserv"}
        assert by_lender["HDFC Bank"].email_count == 2
        assert by_lender["HDFC Bank"].outstanding == 300000
        assert monthly_total(loans) == 12345 + 4000


if __name__ == "__main__":
    unittest.main()
