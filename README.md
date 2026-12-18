# Exp-finder

Finds loan and EMI emails across several Gmail accounts and works out your
monthly EMI total, outstanding loans and anything overdue.

- **Read-only.** Mailboxes are opened read-only and nothing is marked as read.
- **Local.** Results go into `data/loans.db` (SQLite) on this machine only.
- **No installs.** It needs Python 3.10+ and `rich`, which is already on this system.

## 1. Create an App Password for each Gmail account

Do this once for each of your 3 accounts:

1. Turn on 2-Step Verification: https://myaccount.google.com/security
2. Open https://myaccount.google.com/apppasswords, name it `Exp-finder`, and copy the 16-character password.

IMAP is on by default for Gmail. If sign-in fails, check Gmail → Settings → Forwarding and POP/IMAP.

## 2. Add the accounts

```bash
cp .env.example .env
```

Fill in `GMAIL_1_…`, `GMAIL_2_…` and `GMAIL_3_…` in `.env`. You can add up to 9 accounts.
`.env` is in `.gitignore`. Never commit it.

## 3. Run

```bash
python3 -m exp_finder check              # test sign-in for every account
python3 -m exp_finder scan               # search the last 365 days, then show the report
python3 -m exp_finder scan --days 730    # search further back
python3 -m exp_finder report --csv loans.csv
python3 -m exp_finder emails             # see each matched email and what was extracted
python3 -m exp_finder emails --everything --lender HDFC
python3 -m exp_finder reparse            # re-run extraction after changing the rules
```

The first `scan` downloads the matching emails. Later scans only fetch new ones.

## How it works

| File | Job |
|---|---|
| `exp_finder/gmail_client.py` | IMAP sign-in, Gmail search (`X-GM-RAW`), read-only fetch |
| `exp_finder/parser.py` | Email → date, sender, subject, plain text (HTML stripped) |
| `exp_finder/extractor.py` | Rules for EMI amount, loan number, outstanding, due date, EMIs left, lender; sorts each email into loan / overdue / closed / promo |
| `exp_finder/store.py` | SQLite storage, including email text so `reparse` works offline |
| `exp_finder/report.py` | Groups emails into loans by lender + last 4 digits of the loan number; decides status; adds up the monthly total |
| `exp_finder/cli.py` | Commands |

**What counts as a loan:**
- **booking**: a new loan or EMI conversion. Examples: SBI Card Merchant EMI, ICICI EMI on Card, personal loan on card (PLCC), Insta loan, HDFC EasyEMI, CRED cash withdrawal.
- **loan**: a reminder or receipt for a loan account.
- Offers, SIPs or mutual funds, new card approvals and card terms updates are ignored.

**Status:**

| Status | Meaning |
|---|---|
| `active` | The end date (first EMI + tenure) is still ahead, or a reminder arrived in the last 60 days |
| `check` | A loan was booked, but the email has no tenure. Confirm it from the PDF or app |
| `overdue` | A bounce or overdue email arrived in the last 45 days |
| `inactive?` | No reminder for 60+ days |
| `finished` | Past the end date. Shown with `--all` |
| `closed` | A closure or No Dues email arrived. Shown with `--all` |

EMI marks: no mark means it was read from the email. `≈` means it was worked out from amount, rate and tenure. `✎` means it came from `overrides.json`.

## When the EMI is only in a PDF

Many banks (ICICI, HDFC, CRED/Newtap) put the EMI and tenure only in a password-protected PDF
attachment. Those loans show `in PDF?` and are **not** in the monthly total until you fill them in.
`overrides.json` is keyed by the ID column of the report:

```json
{
  "cred-800000": {"emi": 27700, "tenure": 36, "first_emi": "2026-11-05"},
  "icici-card5003-17280": {"status": "closed"}
}
```

Allowed keys: `emi`, `tenure`, `first_emi`, `rate`, `principal`, `status`, `lender`, `note`.
The file is in `.gitignore`.

**If a loan is missing or wrong:** run `python3 -m exp_finder emails --everything`, look at that
email's text, then add a pattern or lender in `extractor.py` and a test in
`tests/test_extractor.py`. Run `reparse` to apply it without downloading again.

## Tests

```bash
python3 -m unittest discover -s tests -t .
```

`test_report.py` covers grouping, end dates and overrides. The pipeline test runs search → fetch → parse → store → report against a fake Gmail server.

## Not yet covered

- PDF attachments (amortisation schedules, KFS). They need `pypdf` plus `cryptography`, which can't be installed here without pip. Use `overrides.json` for now.
- SMS-only lenders, whose details never reach your email.
