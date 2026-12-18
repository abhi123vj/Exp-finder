"""Pull loan facts out of email text.

Rule-based and tuned for Indian bank / NBFC / credit-card emails (₹, Rs., INR, EMI).
Two kinds of useful mail:

* booking  - a new loan or EMI conversion: "Booking Amount Rs 41,873 ... Tenure 06 months
             ... EMI Amount Rs 7,408 ... First EMI Date 01/12/2026", PLCC / Insta loan
             disbursals, CRED cash withdrawals, EasyEMI amortisation schedules.
* loan     - a repayment reminder / receipt for an existing loan account.

Everything is a best guess: run `python -m exp_finder emails` to check matches, and
use overrides.json for numbers that only exist in PDF attachments.
"""

import re
from dataclasses import dataclass
from datetime import date

# ₹ 12,345.00 / Rs.12345/- / INR 1,23,456 / ₹800000.0
AMOUNT = r"(?:₹|\brs\.?|\binr)\s*([0-9][0-9,]*(?:\.[0-9]{1,3})?)"
MIN_AMOUNT = 100.0  # ignore "Rs 1" style noise
FLAGS = re.IGNORECASE


def _rx(pattern: str) -> re.Pattern:
    return re.compile(pattern, FLAGS)


EMI_PATTERNS = [
    # "EMI Amount: Rs. 7,408.17", "your EMI of Rs 6,000", "EMI (Rs) 8,500", "instalment of ₹5,000"
    _rx(r"\b(?:emi|e\.m\.i\.?|equated monthly insta(?:l)?lments?|monthly insta(?:l)?lment|insta(?:l)?lment)"
        r"\s*(?:amount)?\s*(?:\(rs\.?\)|\(₹\))?\s*(?:of|is|:|-|will be|=)?\s*" + AMOUNT),
    # "Rs 4,000 debited towards your EMI"
    _rx(AMOUNT + r"[^.₹]{0,60}?\b(?:towards|for|as)\b[^.₹]{0,25}?\b(?:emi|insta(?:l)?lment)\b"),
]
# Only trusted when the email is clearly about a loan account (not a card bill).
LOAN_DUE_PATTERN = _rx(r"(?:amount due|total due|amount debited|debited (?:with|for|by)|repayment amount)"
                       r"\s*(?:is|of|:|-)?\s*" + AMOUNT)
PRINCIPAL_PATTERNS = [
    _rx(r"(?:booking amount|loan amount|principal amount|sanctioned amount|amount financed|disbursed amount"
        r"|disbursal amount)\s*(?:is|of|:|-)?\s*" + AMOUNT),
    _rx(r"withdrawal of\s*" + AMOUNT),
    _rx(r"(?:we will credit|we have credited|has been credited with|amount of)\s*" + AMOUNT
        + r"(?=[^.]{0,120}(?:loan|plcc|emi|facility))"),
    _rx(r"converted the purchase[^.]{0,120}?for\s*" + AMOUNT),
    _rx(r"transaction amount\s*(?:is|:|-)?\s*" + AMOUNT + r"(?=[^.]{0,200}(?:emi|tenure))"),
]
OUTSTANDING_PATTERN = _rx(
    r"(?:principal outstanding|outstanding principal|outstanding (?:loan )?(?:amount|balance)"
    r"|loan outstanding|total outstanding|principal balance|balance principal)\s*(?:is|of|:|-)?\s*" + AMOUNT
)
RATE_PATTERNS = [
    # "Rate of Interest: 17.00 % p.a.", "1.76% p.m.", "annual rate of interest of 14.99%"
    _rx(r"([0-9]{1,2}(?:\.[0-9]{1,2})?)\s*%\s*(p\.?\s*a\b\.?|per annum|p\.?\s*m\b\.?|per month)"),
    _rx(r"(annual )?(?:rate of interest|interest rate|roi)\s*(?:of|is|:|-|@)?\s*([0-9]{1,2}(?:\.[0-9]{1,2})?)\s*%"),
]
TENURE_PATTERNS = [
    _rx(r"(?<!balance )(?<!remaining )\btenure\s*(?:\(in months\))?\s*(?:of|is|:|-)?\s*([0-9]{1,3})\s*(?:months?)?"),
    _rx(r"\b([0-9]{1,3})\s*months?\s*tenure"),
    _rx(r"(?:for|over)\s*(?:a period of\s*)?([0-9]{1,3})\s*months\b"),
]
FIRST_EMI_PATTERN = _rx(r"first (?:emi|instal?lment)\s*(?:date|due date|due on|on)?\s*(?:\([^)]*\)+)?\s*[:\-]?\s*"
                        r"([0-9]{1,2}[\-/.\s][0-9a-z]{2,9}[\-/.\s][0-9]{2,4})")
LOAN_REF_PATTERN = _rx(
    r"\b(?:loan\s*(?:a/c|account|acct|agreement)\s*(?:no\.?|number|num|#)?|loan\s*(?:no\.?|number|id)"
    r"|lan|agreement\s*no\.?)\s*[:\-]?\s*(?:is\s*)?((?:[x*]{2,}|[0-9])[x*0-9\-]{2,})"
)
CARD_REF_PATTERNS = [
    _rx(r"\bcard\s*(?:no\.?|number|ending(?:\s*with)?|account)?\s*[:\-.]?\s*(?:xx|[x*]+|[0-9]{4,6}[x*]{4,8})?([0-9]{4})\b"),
    _rx(r"\b[0-9]{4,6}[x*]{4,8}([0-9]{4})\b"),  # 652926XXXXXX5447 on its own
]
DUE_DATE_PATTERN = _rx(
    r"due\s*(?:date|on|by)?\s*(?:is\s*)?[:\-]?\s*"
    r"([0-9]{1,2}(?:st|nd|rd|th)?[\s\-/.](?:[a-z]{3,9}|[0-9]{1,2})(?:[\s\-/.,']+[0-9]{2,4})?)"
)
REMAINING_PATTERNS = [
    _rx(r"([0-9]{1,3})\s*(?:emis?|insta(?:l)?lments?)\s*(?:are\s*)?(?:remaining|pending|left|balance)"),
    _rx(r"(?:remaining|pending|balance)\s*(?:no\.?\s*of\s*)?(?:emis?|insta(?:l)?lments?|tenure)"
        r"\s*(?:\(in months\))?\s*[:\-]?\s*([0-9]{1,3})\b"),
]

# A mail that confirms something happened to *your* account. Beats promo wording.
TRANSACTIONAL = _rx(
    r"thank you for (?:booking|choosing our)|as per your request|has been (?:approved|disbursed|credited|booked)"
    r"|successfully credited|we will credit|we have credited|converted the purchase|withdrawal of"
    r"|amorti[sz]ation schedule|repayment schedule|key fact statement|no[\s\-]?dues? certificate"
    r"|emi (?:has been|was) (?:debited|deducted|paid|received)|loan account"
)
BOOKING = _rx(
    r"thank you for booking|has been (?:approved|disbursed|booked)|we will credit|we have credited"
    r"|converted the purchase|withdrawal of|amorti[sz]ation schedule|personal loan on credit card|\bplcc\b"
    r"|insta(?:nt)? ?loan (?:has been|is) (?:booked|disbursed)"
)
NOT_A_LOAN = _rx(r"\bline has been approved|credit line approved|credit card is ready"
                 r"|credit card[^.]{0,60}?has been approved|card has been approved")
PROMO = _rx(
    r"pre-?approved|apply now|get instant|instant loan|eligible for (?:a |an )?(?:personal |home |car )?loan"
    r"|top-?up offer|lowest interest|avail (?:now|a loan)|limited period|check your eligibility|claim it"
    r"|offer valid|offer validity|offer for you|book it now|check emi plans?|view (?:my|your) offer"
    r"|loan (?:benefit|option) available|is ready\b.{0,20}claim|personal loan from|no security needed"
    r"|explore your|convert (?:your )?(?:credit card )?(?:purchases?|spends?) into|\boffers?\b on"
)
INVESTMENT = _rx(r"\bsip\b|mutual fund|scheme name|\bnav\b|\bfolio\b")
CLOSED = _rx(
    r"\bloan\s*(?:account|a/c|acct)?\s*(?:no\.?|number)?\s*[:\-]?\s*(?:[x*0-9\-]{3,}\s*)?"
    r"(?:has been |is |was |stands )?(?:now )?(?:successfully )?(?:closed|foreclosed|pre-?closed|fully repaid)"
    r"|no[\s\-]?dues? certificate|\bnoc\b|closure of (?:your )?loan|loan closure"
)
OVERDUE = _rx(r"bounced|dishonou?red|overdue|unpaid emi|missed (?:your )?emi|not been (?:paid|received)")

# Longer / more specific keys first; matched against sender name + email address.
LENDERS: list[tuple[str, str]] = [
    ("newtap", "CRED cash (Newtap/L&T)"), ("hdbfs", "HDB Financial"), ("hdb financial", "HDB Financial"),
    ("hdfc", "HDFC Bank"), ("icici", "ICICI Bank"), ("axis", "Axis Bank"),
    ("sbicard", "SBI Card"), ("sbi", "SBI"), ("state bank", "SBI"),
    ("kotak", "Kotak Mahindra"), ("bajaj", "Bajaj Finserv"),
    ("tatacapital", "Tata Capital"), ("tata capital", "Tata Capital"),
    ("idfc", "IDFC First Bank"), ("indusind", "IndusInd Bank"), ("yes.bank", "Yes Bank"),
    ("yesbank", "Yes Bank"), ("yes bank", "Yes Bank"),
    ("homecredit", "Home Credit"), ("home credit", "Home Credit"),
    ("lichousing", "LIC Housing Finance"), ("lic hfl", "LIC Housing Finance"),
    ("pnb", "Punjab National Bank"), ("bankofbaroda", "Bank of Baroda"), ("bobcard", "BOBCARD"),
    ("getonecard", "OneCard"), ("canara", "Canara Bank"), ("scapia", "Scapia Federal"),
    ("unionbank", "Union Bank"), ("federal", "Federal Bank"), ("southindianbank", "South Indian Bank"),
    ("south indian bank", "South Indian Bank"), ("ksfe", "KSFE"), ("esaf", "ESAF Bank"),
    ("aubank", "AU Small Finance Bank"), ("muthoot", "Muthoot Finance"), ("manappuram", "Manappuram"),
    ("cholamandalam", "Cholamandalam"), ("chola", "Cholamandalam"), ("mahindra finance", "Mahindra Finance"),
    ("shriram", "Shriram Finance"), ("ltfs", "L&T Finance"), ("l&t finance", "L&T Finance"),
    ("tvscredit", "TVS Credit"), ("tvs credit", "TVS Credit"), ("herofincorp", "Hero FinCorp"),
    ("iifl", "IIFL"), ("poonawalla", "Poonawalla Fincorp"), ("piramal", "Piramal Finance"),
    ("adityabirla", "Aditya Birla Capital"), ("aditya birla", "Aditya Birla Capital"),
    ("dmifinance", "DMI Finance"), ("navi", "Navi"), ("kreditbee", "KreditBee"), ("moneyview", "MoneyView"),
    ("fibe", "Fibe"), ("earlysalary", "Fibe"), ("paysense", "PaySense"), ("lazypay", "LazyPay"),
    ("zestmoney", "ZestMoney"), ("slice", "slice"), ("simpl", "Simpl"),
]
PROMO_SENDERS = _rx(r"^(?:offers?|promo(?:tions?)?|marketing|newsletter|deals)[@.]|@offers\.|digest\.")

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


@dataclass
class Extraction:
    lender: str
    loan_ref: str  # last 4 digits of a loan account number, or ""
    card_ref: str  # last 4 digits of the credit card the loan/EMI sits on, or ""
    kind: str  # booking | loan | overdue | closed | promo | investment | other
    emi: float | None
    principal: float | None
    rate: float | None  # % per year
    tenure: int | None  # months
    first_emi: str  # ISO date or ""
    outstanding: float | None
    due: str
    remaining: int | None


def parse_amount(raw: str) -> float | None:
    try:
        value = float(raw.replace(",", ""))
    except ValueError:
        return None
    return value if value >= MIN_AMOUNT else None


def parse_loose_date(raw: str) -> str:
    """'01/12/2026', '05-Jan-2027', '18 Dec 26' -> '2026-12-01' (day first, Indian style)."""
    parts = re.split(r"[\-/.\s']+", raw.strip().lower())
    if len(parts) != 3:
        return ""
    day, month, year = parts
    try:
        d = int(re.sub(r"\D", "", day))
        m = int(month) if month.isdigit() else MONTHS.get(month[:3], 0)
        y = int(year)
        y = y + 2000 if y < 100 else y
        return date(y, m, d).isoformat()
    except ValueError:
        return ""


def _first_amount(patterns: list[re.Pattern], text: str) -> float | None:
    for pattern in patterns:
        for match in pattern.finditer(text):
            value = parse_amount(match.group(1))
            if value is not None:
                return value
    return None


def find_lender(sender_name: str, sender_email: str, subject: str = "") -> str:
    haystack = f"{sender_name} {sender_email}".lower()
    for key, name in LENDERS:
        if key in haystack:
            return name
    for key, name in LENDERS:  # forwarded mail: try the subject too
        if re.search(rf"\b{re.escape(key)}\b", subject.lower()):
            return name
    if sender_name:
        return sender_name
    domain = sender_email.split("@")[-1]
    return domain.split(".")[-2] if domain.count(".") >= 1 else domain


def find_loan_ref(text: str) -> str:
    for match in LOAN_REF_PATTERN.finditer(text):
        digits = re.sub(r"\D", "", match.group(1))
        if len(digits) >= 3:
            return digits[-4:]
    return ""


def find_card_ref(text: str) -> str:
    for pattern in CARD_REF_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(1)
    return ""


def find_rate(text: str) -> float | None:
    match = RATE_PATTERNS[0].search(text)
    if match:
        value = float(match.group(1))
        return round(value * 12, 2) if "m" in match.group(2).lower() else value
    match = RATE_PATTERNS[1].search(text)
    if match:
        return float(match.group(2))
    return None


def find_tenure(text: str) -> int | None:
    for pattern in TENURE_PATTERNS:
        match = pattern.search(text)
        if match and 1 <= int(match.group(1)) <= 360:
            return int(match.group(1))
    return None


def find_remaining(text: str) -> int | None:
    for pattern in REMAINING_PATTERNS:
        match = pattern.search(text)
        if match and 0 <= int(match.group(1)) <= 400:
            return int(match.group(1))
    return None


def classify(full: str, sender_email: str, *, emi, principal, loan_ref, is_loan_mail) -> str:
    transactional = bool(TRANSACTIONAL.search(full))
    if CLOSED.search(full):
        return "closed"
    if INVESTMENT.search(full) and not loan_ref and "loan" not in full.lower():
        return "investment"
    if NOT_A_LOAN.search(full):
        return "other"
    if not transactional and (PROMO.search(full) or PROMO_SENDERS.search(sender_email)):
        return "promo"
    if BOOKING.search(full):
        return "booking"
    if OVERDUE.search(full) and (emi or loan_ref or is_loan_mail):
        return "overdue"
    if loan_ref or (emi and (transactional or is_loan_mail)):
        return "loan"
    return "other"


def extract(sender_name: str, sender_email: str, subject: str, text: str) -> Extraction:
    full = f"{subject} . {text}"
    lower = full.lower()
    is_loan_mail = "loan" in lower and "credit card" not in lower

    emi = _first_amount(EMI_PATTERNS, full)
    if emi is None and is_loan_mail:
        emi = _first_amount([LOAN_DUE_PATTERN], full)
    principal = _first_amount(PRINCIPAL_PATTERNS, full)
    loan_ref = find_loan_ref(full)
    kind = classify(full, sender_email, emi=emi, principal=principal, loan_ref=loan_ref,
                    is_loan_mail=is_loan_mail)
    if kind in ("promo", "investment", "other"):
        # Fee tables and offers mention EMIs and amounts that aren't yours.
        emi = principal = None
    first_emi = FIRST_EMI_PATTERN.search(full)
    due = DUE_DATE_PATTERN.search(full)

    return Extraction(
        lender=find_lender(sender_name, sender_email, subject),
        loan_ref=loan_ref,
        card_ref=find_card_ref(full),
        kind=kind,
        emi=emi,
        principal=principal,
        rate=find_rate(full),
        tenure=find_tenure(full),
        first_emi=parse_loose_date(first_emi.group(1)) if first_emi else "",
        outstanding=_first_amount([OUTSTANDING_PATTERN], full),
        due=due.group(1).strip(" ,.") if due else "",
        remaining=find_remaining(full),
    )
