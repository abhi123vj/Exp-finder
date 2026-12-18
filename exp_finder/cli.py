"""Command line: check | scan | report | emails | reparse."""

import argparse
import imaplib
import socket
import sys
from pathlib import Path

from rich.console import Console
from rich.progress import Progress
from rich.table import Table

from . import store
from .config import ATTACHMENTS_DIR, DB_PATH, OVERRIDES_PATH, load_accounts
from .extractor import extract
from .gmail_client import TOPICS, GmailClient, build_query
from .parser import parse_message
from .report import load_loans, load_overrides, monthly_total, since, write_csv

console = Console()

LOGIN_HELP = (
    "Use a 16-character App Password (https://myaccount.google.com/apppasswords), "
    "not your normal password. 2-Step Verification must be on."
)


def rupees(value: float | None) -> str:
    """Indian digit grouping: ₹3,10,000."""
    if value is None:
        return "—"
    digits = str(round(value))
    head, tail = digits[:-3], digits[-3:]
    while len(head) > 2:
        tail = f"{head[-2:]},{tail}"
        head = head[:-2]
    return f"₹{head},{tail}" if head else f"₹{tail}"


def _accounts(only: str | None):
    accounts = load_accounts()
    if only:
        accounts = [a for a in accounts if only in (a.label, a.email)]
    if not accounts:
        console.print("[red]No Gmail accounts configured.[/] Copy .env.example to .env and fill it in.")
        sys.exit(1)
    return accounts


def cmd_check(args) -> None:
    for account in _accounts(args.account):
        try:
            with GmailClient(account):
                console.print(f"[green]✓[/] {account.label} ({account.email}) signed in")
        except imaplib.IMAP4.error as exc:
            console.print(f"[red]✗[/] {account.label} ({account.email}): {exc}\n  {LOGIN_HELP}")
        except (OSError, socket.error) as exc:
            console.print(f"[red]✗[/] {account.label}: network error: {exc}")


def cmd_scan(args) -> None:
    topics = tuple(t.strip() for t in args.topics.split(",") if t.strip())
    unknown = set(topics) - set(TOPICS)
    if unknown:
        console.print(f"[red]Unknown topic(s): {', '.join(unknown)}. Use: {', '.join(TOPICS)}[/]")
        sys.exit(1)
    query = build_query(args.days, topics)
    total_new = 0
    with store.connect(DB_PATH) as conn:
        for account in _accounts(args.account):
            try:
                with GmailClient(account) as client:
                    uids = client.search(query)
                    if args.max and len(uids) > args.max:
                        uids = uids[-args.max :]  # newest
                    ids = client.message_ids(uids)
                    seen = store.known_ids(conn, account.email)
                    todo = [uid for uid in uids if ids.get(uid) not in seen]
                    console.print(
                        f"[bold]{account.label}[/]: {len(uids)} matching emails, {len(todo)} new"
                    )
                    with Progress(console=console, transient=True) as progress:
                        task = progress.add_task("Reading", total=len(todo))
                        for msgid, msg in client.fetch(todo):
                            parsed = parse_message(msg)
                            ex = extract(parsed.sender_name, parsed.sender_email, parsed.subject, parsed.text)
                            store.save(conn, account.email, msgid, parsed, ex)
                            progress.advance(task)
                            total_new += 1
                    conn.commit()
            except imaplib.IMAP4.error as exc:
                console.print(f"[red]✗ {account.label}: {exc}[/]\n  {LOGIN_HELP}")
            except OSError as exc:
                console.print(f"[red]✗ {account.label}: network error: {exc}[/]")
    console.print(f"Saved {total_new} new emails to {DB_PATH}\n")
    cmd_report(args)


def cmd_report(args) -> None:
    try:
        overrides = load_overrides(OVERRIDES_PATH)
    except ValueError as exc:
        console.print(f"[red]{OVERRIDES_PATH.name} is not valid JSON: {exc}[/]")
        sys.exit(1)
    with store.connect(DB_PATH) as conn:
        loans = load_loans(conn, overrides)
    unknown_ids = set(overrides) - {l.id for l in loans}
    if not getattr(args, "all", False):
        loans = [l for l in loans if l.status not in ("closed", "finished")]
    if not loans:
        console.print("No loans found yet. Run [bold]python -m exp_finder scan[/] first.")
        return

    table = Table(title="Loans found in your email")
    for col, justify in [("ID", "left"), ("Lender", "left"), ("On", "left"), ("Borrowed", "right"),
                         ("Rate", "right"), ("EMI / month", "right"), ("Ends", "left"), ("Left", "right"),
                         ("Status", "left"), ("Account", "left")]:
        table.add_column(col, justify=justify, overflow="fold")
    colors = {"active": "green", "overdue": "bold red", "check": "yellow", "inactive?": "yellow",
              "finished": "dim", "closed": "dim"}
    marks = {"computed": " ≈", "manual": " ✎", "email": ""}
    for l in loans:
        emi = rupees(l.emi) + marks.get(l.emi_source, "") if l.emi else "[yellow]in PDF?[/]"
        table.add_row(
            l.id, l.lender, l.ref or "—", rupees(l.principal), f"{l.rate:g}%" if l.rate else "—", emi,
            l.end.strftime("%b %Y") if l.end else "—", "—" if l.emis_left is None else str(l.emis_left),
            f"[{colors.get(l.status, 'white')}]{l.status}[/]",
            ", ".join(sorted(a.split("@")[0] for a in l.accounts)),
        )
    console.print(table)

    counted = [l for l in loans if l.counts_monthly]
    console.print(f"\n[bold]Monthly EMI total: {rupees(monthly_total(loans))}[/] from {len(counted)} loan(s) "
                  "with a known EMI")
    missing = [l for l in loans if l.needs_emi]
    if missing:
        console.print(f"[yellow]{len(missing)} loan(s) have no EMI in the email body "
                      f"(usually it is in the password-protected PDF):[/] "
                      + ", ".join(f"{l.lender} {rupees(l.principal)}" for l in missing))
        console.print(f"  Add their EMI to [bold]{OVERRIDES_PATH.name}[/] to include them, e.g. "
                      f'{{"{missing[0].id}": {{"emi": 8000, "tenure": 24}}}}')
    console.print("[dim]≈ worked out from amount, rate and tenure · ✎ from overrides.json · "
                  "'check' = no tenure in the email[/]")
    for oid in sorted(unknown_ids):
        console.print(f"[yellow]overrides.json: no loan with id {oid!r}[/]")

    if getattr(args, "csv", None):
        write_csv(loans, Path(args.csv))
        console.print(f"Wrote {args.csv}")


def cmd_emails(args) -> None:
    sql = "SELECT * FROM emails WHERE date >= ?"
    params: list = [since(args.days)]
    if not args.everything:
        sql += " AND kind IN ('booking','loan','overdue','closed')"
    if args.lender:
        sql += " AND lender LIKE ?"
        params.append(f"%{args.lender}%")
    sql += " ORDER BY date DESC LIMIT ?"
    params.append(args.limit)
    with store.connect(DB_PATH) as conn:
        rows = conn.execute(sql, params).fetchall()
    table = Table(title="Matched emails (newest first)")
    for col in ("Date", "Account", "Lender", "Ref", "Kind", "Borrowed", "EMI", "Tenure", "Subject"):
        table.add_column(col, overflow="fold")
    for r in rows:
        ref = f"loan …{r['loan_ref']}" if r["loan_ref"] else (f"card …{r['card_ref']}" if r["card_ref"] else "")
        table.add_row(r["date"][:10], r["account"].split("@")[0], r["lender"], ref, r["kind"],
                      rupees(r["principal"]), rupees(r["emi"]), str(r["tenure"] or ""), r["subject"][:70])
    console.print(table)


def cmd_reparse(args) -> None:
    with store.connect(DB_PATH) as conn:
        rows = conn.execute("SELECT account, msgid, sender_name, sender_email, subject, text FROM emails").fetchall()
        for r in rows:
            ex = extract(r["sender_name"] or "", r["sender_email"] or "", r["subject"] or "", r["text"] or "")
            store.update_extraction(conn, r["account"], r["msgid"], ex)
    console.print(f"Re-extracted {len(rows)} stored emails.\n")
    cmd_report(args)


def cmd_pdfs(args) -> None:
    from .attachments import download_and_read
    from .pdf import candidate_passwords, pdftotext_available

    if not pdftotext_available():
        console.print("[red]pdftotext not found. Install poppler-utils.[/]")
        sys.exit(1)
    sql = "SELECT account, msgid, date, subject FROM emails WHERE date >= ?"
    params: list = [since(args.days)]
    for column, value in (("sender_email", args.sender), ("subject", args.subject)):
        if value:
            sql += f" AND {column} LIKE ?"
            params.append(f"%{value}%")
    sql += " ORDER BY date"
    with store.connect(DB_PATH) as conn:
        rows = conn.execute(sql, params).fetchall()
    if not rows:
        console.print("No stored emails match. Run scan first, or loosen --sender / --subject.")
        return
    accounts = _accounts(args.account)
    with Progress(console=console, transient=True) as progress:
        task = progress.add_task("Downloading", total=len(rows))
        results = download_and_read(rows, accounts, ATTACHMENTS_DIR, candidate_passwords(),
                                    on_progress=lambda: progress.advance(task))
    table = Table(title=f"PDF attachments ({ATTACHMENTS_DIR})")
    for col in ("Date", "Subject", "File", "Opened"):
        table.add_column(col, overflow="fold")
    for r in results:
        table.add_row(r.date[:10], r.subject[:60], r.path.name[-40:],
                      "[green]yes[/]" if r.opened else "[yellow]password?[/]")
    console.print(table)
    if any(not r.opened for r in results):
        console.print("Locked PDFs: add PDF_NAMES, PDF_DOB, PDF_MOBILE, PDF_CARDS to .env (see .env.example) "
                      "and run this again. Text of opened PDFs is saved next to each PDF as .txt")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="exp_finder", description="Find EMIs and loans in your Gmail accounts.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("check", help="test sign-in for each account")
    p.add_argument("--account", help="only this label or email")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("scan", help="read loan/EMI emails from all accounts, then show the report")
    p.add_argument("--days", type=int, default=365, help="how far back to search (default 365)")
    p.add_argument("--max", type=int, default=2000, help="max emails per account (newest kept)")
    p.add_argument("--topics", default="loans,subscriptions,cards", help="comma list: loans,subscriptions,cards")
    p.add_argument("--account", help="only this label or email")
    p.add_argument("--csv", help="also export the report to this CSV file")
    p.set_defaults(func=cmd_scan)

    for name, func, help_text in [("report", cmd_report, "show loans and monthly EMI total"),
                                  ("reparse", cmd_reparse, "re-run extraction on stored emails")]:
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--all", action="store_true", help="include closed and finished loans")
        p.add_argument("--csv", help="export to this CSV file")
        p.set_defaults(func=func)

    p = sub.add_parser("emails", help="list matched emails, to check what was extracted")
    p.add_argument("--days", type=int, default=365)
    p.add_argument("--lender", help="filter by lender name")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--everything", action="store_true", help="include promos and non-loan mail")
    p.set_defaults(func=cmd_emails)

    p = sub.add_parser("pdfs", help="download PDF attachments of stored emails and unlock them")
    p.add_argument("--sender", help="sender email contains")
    p.add_argument("--subject", help="subject contains")
    p.add_argument("--days", type=int, default=90)
    p.add_argument("--account", help="only this label or email")
    p.set_defaults(func=cmd_pdfs)

    args = parser.parse_args(argv)
    args.func(args)
