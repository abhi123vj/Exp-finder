"""Group loan emails into loans and work out the monthly EMI total."""

import csv
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

LOAN_KINDS = ("booking", "loan", "overdue", "closed")
STALE_AFTER_DAYS = 60  # loan-account reminders: no email for this long -> probably finished
OVERDUE_WINDOW_DAYS = 45
FOLLOW_UP_DAYS = 30  # KFS / schedule letters arriving after a booking belong to it
OVERRIDE_FIELDS = {"emi", "principal", "rate", "tenure", "first_emi", "status", "note", "lender"}


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    for day in (d.day, 30, 29, 28):
        try:
            return date(year, month, day)
        except ValueError:
            continue
    raise ValueError(d)


def emi_formula(principal: float, annual_rate: float, months: int) -> float:
    r = annual_rate / 12 / 100
    if r == 0:
        return principal / months
    growth = (1 + r) ** months
    return principal * r * growth / (growth - 1)


def _today() -> date:
    return datetime.now(timezone.utc).date()


@dataclass
class Loan:
    lender: str
    loan_ref: str = ""
    card_ref: str = ""
    origin: str = "loan"  # booking | loan
    principal: float | None = None
    rate: float | None = None
    tenure: int | None = None
    first_emi: str = ""
    emi: float | None = None
    emi_source: str = ""  # email | computed | manual
    outstanding: float | None = None
    remaining: int | None = None
    due: str = ""
    first_seen: str = ""
    last_seen: str = ""
    last_emi_date: str = ""
    closed_date: str = ""
    overdue_date: str = ""
    status_override: str = ""
    note: str = ""
    accounts: set[str] = field(default_factory=set)
    email_count: int = 0
    fixed_id: str = ""  # frozen before overrides, so filling in a principal keeps the id

    @property
    def id(self) -> str:
        if self.fixed_id:
            return self.fixed_id
        name = re.sub(r"[^a-z0-9]+", "", self.lender.split()[0].lower()) or "loan"
        parts = [name]
        if self.loan_ref:
            parts.append(f"loan{self.loan_ref}")
        if self.card_ref:
            parts.append(f"card{self.card_ref}")
        parts.append(str(round(self.principal)) if self.principal else self.first_seen[:7])
        return "-".join(parts)

    @property
    def ref(self) -> str:
        if self.loan_ref:
            return f"loan …{self.loan_ref}"
        return f"card …{self.card_ref}" if self.card_ref else ""

    @property
    def start(self) -> date | None:
        if self.first_emi:
            return date.fromisoformat(self.first_emi)
        if self.origin == "booking" and self.first_seen:
            return add_months(datetime.fromisoformat(self.first_seen).date(), 1)
        return None

    @property
    def end(self) -> date | None:
        if self.tenure and self.start:
            return add_months(self.start, self.tenure - 1)
        return None

    @property
    def emis_left(self) -> int | None:
        end = self.end
        if end is None:
            return self.remaining
        today = _today()
        if end < today:
            return 0
        months = (end.year - today.year) * 12 + end.month - today.month
        return months + (1 if end.day >= today.day else 0)

    @property
    def status(self) -> str:
        if self.status_override:
            return self.status_override
        today = _today()
        if self.closed_date and self.closed_date >= (self.last_emi_date or ""):
            return "closed"
        if self.overdue_date and (today - datetime.fromisoformat(self.overdue_date).date()).days <= OVERDUE_WINDOW_DAYS:
            return "overdue"
        if self.end is not None:
            return "active" if self.end >= today else "finished"
        if self.origin == "booking":
            return "check"  # no tenure in the email: confirm in the PDF / app
        if self.last_seen and (today - datetime.fromisoformat(self.last_seen).date()).days > STALE_AFTER_DAYS:
            return "inactive?"
        return "active"

    @property
    def counts_monthly(self) -> bool:
        return self.emi is not None and self.status in ("active", "overdue")

    @property
    def needs_emi(self) -> bool:
        return self.emi is None and self.status in ("active", "overdue", "check")


def _absorb(loan: Loan, row) -> None:
    loan.email_count += 1
    loan.accounts.add(row["account"])
    loan.first_seen = loan.first_seen or row["date"]
    loan.last_seen = row["date"]
    for name in ("principal", "rate", "tenure", "outstanding", "remaining"):
        if row[name] is not None and (name != "principal" or loan.principal is None):
            setattr(loan, name, row[name])
    for name in ("first_emi", "due"):
        if row[name]:
            setattr(loan, name, row[name])
    if row["emi"]:
        loan.emi, loan.emi_source, loan.last_emi_date = row["emi"], "email", row["date"]
    if row["kind"] == "booking":
        loan.origin = "booking"
    elif row["kind"] == "closed":
        loan.closed_date = row["date"]
    elif row["kind"] == "overdue":
        loan.overdue_date = row["date"]


def _days_between(a: str, b: str) -> int:
    return abs((datetime.fromisoformat(a) - datetime.fromisoformat(b)).days)


def _find(loans: list[Loan], row) -> Loan | None:
    lender, card = row["lender"], row["card_ref"] or ""
    if row["loan_ref"]:
        return next((l for l in loans if l.lender == lender and l.loan_ref == row["loan_ref"]), None)
    same = [l for l in loans if l.lender == lender and l.card_ref == card and not l.loan_ref]
    if row["kind"] == "booking" and not card and not row["principal"]:
        # A letter with neither card nor amount (e.g. a customer-care reply) belongs to the
        # lender's most recent booking, whichever card it was on.
        same = [l for l in loans if l.lender == lender and not l.loan_ref]
    if row["kind"] == "booking":
        for loan in reversed(same):
            if row["principal"] and loan.principal and abs(loan.principal - row["principal"]) < 1:
                return loan  # the same booking mailed again
            if loan.origin == "booking" and _days_between(loan.last_seen, row["date"]) <= FOLLOW_UP_DAYS:
                if not (row["principal"] and loan.principal):
                    return loan  # follow-up letter (KFS, schedule) for that booking
        return None
    if row["kind"] in ("closed", "overdue"):
        return same[-1] if same else None
    if row["emi"]:
        return next((l for l in same if l.emi and abs(l.emi - row["emi"]) < 1), None)
    return None


def build_loans(rows, overrides: dict | None = None) -> list[Loan]:
    """rows: emails ordered oldest first."""
    loans: list[Loan] = []
    for row in rows:
        if row["kind"] not in LOAN_KINDS:
            continue
        loan = _find(loans, row)
        if loan is None:
            if not (row["loan_ref"] or row["emi"] or row["principal"] or row["kind"] in ("booking", "closed")):
                continue
            loan = Loan(lender=row["lender"], loan_ref=row["loan_ref"] or "", card_ref=row["card_ref"] or "")
            loans.append(loan)
        _absorb(loan, row)

    for loan in loans:
        if loan.emi is None and loan.principal and loan.rate and loan.tenure:
            loan.emi, loan.emi_source = emi_formula(loan.principal, loan.rate, loan.tenure), "computed"
        loan.fixed_id = loan.id
        apply_override(loan, (overrides or {}).get(loan.id))

    order = {"overdue": 0, "active": 1, "check": 2, "inactive?": 3, "finished": 4, "closed": 5}
    return sorted(loans, key=lambda l: (order.get(l.status, 9), -(l.emi or 0), -(l.principal or 0)))


def apply_override(loan: Loan, data: dict | None) -> None:
    if not data:
        return
    for key, value in data.items():
        if key not in OVERRIDE_FIELDS or value in (None, ""):
            continue
        if key == "status":
            loan.status_override = str(value)
        elif key == "emi":
            loan.emi, loan.emi_source = float(value), "manual"
        else:
            setattr(loan, key, value)


def load_overrides(path: Path) -> dict:
    if not path.exists():
        return {}
    data = json.loads(path.read_text())
    return {k: v for k, v in data.items() if not k.startswith("_")}


def load_loans(conn, overrides: dict | None = None) -> list[Loan]:
    placeholders = ",".join("?" * len(LOAN_KINDS))
    rows = conn.execute(
        f"SELECT * FROM emails WHERE kind IN ({placeholders}) AND sender_email != account ORDER BY date",
        LOAN_KINDS
    ).fetchall()
    return build_loans(rows, overrides)


def monthly_total(loans: list[Loan]) -> float:
    return sum(l.emi for l in loans if l.counts_monthly and l.emi)


def write_csv(loans: list[Loan], path: Path) -> None:
    with path.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["id", "lender", "ref", "status", "principal", "rate_pa", "tenure_months", "emi",
                         "emi_source", "first_emi", "ends", "emis_left", "outstanding", "first_seen",
                         "last_seen", "accounts", "emails", "note"])
        for l in loans:
            writer.writerow([l.id, l.lender, l.ref, l.status, l.principal or "", l.rate or "", l.tenure or "",
                             round(l.emi, 2) if l.emi else "", l.emi_source, l.first_emi,
                             l.end.isoformat() if l.end else "", "" if l.emis_left is None else l.emis_left,
                             l.outstanding or "", l.first_seen[:10], l.last_seen[:10],
                             " ".join(sorted(l.accounts)), l.email_count, l.note])


def since(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
