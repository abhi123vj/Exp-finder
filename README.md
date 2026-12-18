# Exp-finder

A command-line tool that finds loan and EMI emails across several Gmail accounts and works out your
monthly EMI total, outstanding loans and anything overdue. It is tuned for emails from Indian banks,
lenders and card issuers (₹, Rs, INR).

- **Read-only.** Mailboxes are opened read-only and nothing is marked as read.
- **Local.** Mail is fetched from Gmail over IMAP; everything it saves stays in `data/` on your machine.
- **Best effort.** Extraction is rule-based, so check the results against your lender's app or statement.

## Requirements

- Python 3.10 or newer
- [`rich`](https://pypi.org/project/rich/) 13.7 or newer: `pip install -r requirements.txt`, or your
  system's package
- Optional, for the `pdfs` command: `pdftotext` from `poppler-utils`

## Setup

### 1. Create an App Password for each Gmail account

1. Turn on 2-Step Verification: https://myaccount.google.com/security
2. Open https://myaccount.google.com/apppasswords, name it `Exp-finder`, and copy the 16-character password.

If sign-in fails, check Gmail → Settings → Forwarding and POP/IMAP.

### 2. Add the accounts

```bash
cp .env.example .env
```

Fill in `GMAIL_1_LABEL`, `GMAIL_1_EMAIL` and `GMAIL_1_APP_PASSWORD`, then `GMAIL_2_…` and so on, up to 9
accounts. An account without both an email and a password is skipped.

### 3. Check sign-in and scan

```bash
python3 -m exp_finder check   # test sign-in for every account
python3 -m exp_finder scan    # search the last 365 days, then show the report
```

The first scan downloads the matching emails. Later scans only fetch new ones.

## Commands

Run each as `python3 -m exp_finder <command>`. Add `--help` to see all options.

| Command | What it does | Main options |
|---|---|---|
| `check` | Tests sign-in | `--account` |
| `scan` | Fetches matching emails, then shows the report | `--days` (365), `--max` per account (2000), `--topics`, `--account`, `--csv` |
| `report` | Shows loans and the monthly EMI total | `--all` (include closed and finished), `--csv` |
| `emails` | Lists matched emails and what was extracted | `--lender`, `--days`, `--limit` (50), `--everything` |
| `reparse` | Re-runs extraction on stored emails, without downloading | `--all`, `--csv` |
| `pdfs` | Downloads PDF attachments of stored emails and unlocks them | `--sender`, `--subject`, `--days` (90), `--account` |

`--account` takes a label or an email address. `--topics` is a comma list of `loans`, `subscriptions` and
`cards` (all three by default). The topics widen the search, but the report covers loans and EMIs only.

```bash
python3 -m exp_finder scan --days 730                      # search further back
python3 -m exp_finder report --csv loans.csv               # export
python3 -m exp_finder emails --everything --lender HDFC    # include promos and non-loan mail
python3 -m exp_finder pdfs --sender hdfc                   # get that lender's attachments
```

## Reading the report

**What counts as a loan:**

- **Booking:** a new loan or EMI conversion, such as a card merchant EMI, EMI on card, personal loan on
  card, Insta loan, EasyEMI or cash withdrawal.
- **Loan:** a reminder or receipt for an existing loan account.
- Offers, SIPs and mutual funds, new card approvals and card terms updates are ignored.

**Status:**

| Status | Meaning |
|---|---|
| `active` | The end date (first EMI + tenure) is still ahead, or, with no tenure, a reminder arrived in the last 60 days |
| `check` | A loan was booked, but the email has no tenure. Confirm it from the PDF or app |
| `overdue` | A bounce or overdue email arrived in the last 45 days |
| `inactive?` | No reminder for more than 60 days |
| `finished` | Past the end date. Shown with `--all` |
| `closed` | A closure or No Dues email arrived. Shown with `--all` |

The monthly total adds up `active` and `overdue` loans that have a known EMI.

**EMI marks:** no mark means it was read from the email, `≈` means it was worked out from amount, rate
and tenure, and `✎` means it came from `overrides.json`.

## Password-protected PDFs

Many lenders put the EMI and tenure only in a locked PDF. To open them, add your details to `.env`
(`PDF_NAMES`, `PDF_DOB`, `PDF_MOBILE`, `PDF_CARDS` or `PDF_PASSWORDS`; see `.env.example`) and run
`pdfs`. The passwords are built and tried on your machine only.

Each PDF is saved under `data/attachments/`, with its text in a `.txt` file next to it. **The report does
not read these files.** Look up the numbers there and add them to `overrides.json`.

## Overrides

A loan showing `in PDF?` has no known EMI and is **not** in the monthly total. Fill in the gaps, or
correct a wrong value, in `overrides.json`, keyed by the ID column of the report:

```json
{
  "hdfc-loan1234-500000": {"emi": 11000, "tenure": 60, "first_emi": "2027-01-05"},
  "icici-card1234-20000": {"status": "closed"}
}
```

Allowed keys: `emi`, `tenure`, `first_emi`, `rate`, `principal`, `status`, `lender`, `note`.

## Privacy

`.env`, `data/`, `overrides.json` and `*.csv` files are listed in `.gitignore`. Never commit them:
they hold your app passwords, personal details, email text and statements. None of them are encrypted
by this tool, so protect the machine they are on, and revoke an App Password if you stop using it.

The paths can be moved with the `EXP_FINDER_DB`, `EXP_FINDER_ATTACHMENTS` and `EXP_FINDER_OVERRIDES`
environment variables.

## Development

| File | Job |
|---|---|
| `exp_finder/cli.py` | Commands |
| `exp_finder/config.py` | Accounts and paths from `.env` |
| `exp_finder/gmail_client.py` | IMAP sign-in, Gmail search (`X-GM-RAW`), read-only fetch |
| `exp_finder/parser.py` | Email → date, sender, subject, plain text |
| `exp_finder/extractor.py` | Rules for lender, amounts, dates and the kind of email |
| `exp_finder/store.py` | SQLite storage, including email text so `reparse` works offline |
| `exp_finder/report.py` | Groups emails into loans, decides status, adds up the monthly total |
| `exp_finder/attachments.py`, `exp_finder/pdf.py` | Download PDF attachments and extract their text |

Run the tests:

```bash
python3 -m unittest discover -s tests -t .
```

**If a loan is missing or wrong:** run `python3 -m exp_finder emails --everything`, find the email, add a
pattern or lender in `extractor.py` and a test in `tests/test_extractor.py`, then run `reparse`.

## Limitations

- PDF text is not fed into the report.
- Loans whose details arrive only by SMS are not found.
