"""Open (password-protected) PDF attachments with poppler's pdftotext.

Bank PDFs use passwords built from your details, e.g. first 4 letters of your
name + DDMM of birth, or + last 4 card digits. `candidate_passwords` builds the
usual Indian bank combinations from PDF_* values in .env; nothing is sent anywhere.
"""

import itertools
import os
import shutil
import subprocess
from pathlib import Path


def pdftotext_available() -> bool:
    return shutil.which("pdftotext") is not None


def _run(path: Path, password: str | None) -> subprocess.CompletedProcess:
    cmd = ["pdftotext", "-layout"]
    if password is not None:
        cmd += ["-upw", password]
    cmd += [str(path), "-"]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=60)


def extract_text(path: Path, passwords: list[str]) -> tuple[str | None, str | None]:
    """Return (text, password used). Tries no password first. (None, None) if all fail."""
    for password in [None, *passwords]:
        result = _run(path, password)
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout, password
    return None, None


def _env_list(name: str) -> list[str]:
    return [v.strip() for v in os.getenv(name, "").split(",") if v.strip()]


def candidate_passwords() -> list[str]:
    """Combinations from .env:

    PDF_NAMES   names as printed on cards/statements, e.g. "S ABHIRAM,ABHIRAM S"
    PDF_DOB     date of birth DD-MM-YYYY
    PDF_MOBILE  registered mobile number(s)
    PDF_CARDS   last 4 digits of your cards
    PDF_PASSWORDS  any exact passwords to try as well
    """
    # "S ABHIRAM" -> SABH, "ABHIRAM S" -> ABHI (banks ignore spaces and dots); try all cases.
    letters = ["".join(ch for ch in name if ch.isalpha()) for name in _env_list("PDF_NAMES")]
    name4s = list(dict.fromkeys(
        variant for word in letters if len(word) >= 4
        for variant in (word[:4].upper(), word[:4].lower(), word[:4].capitalize())
    ))

    suffixes: list[str] = []
    dob = os.getenv("PDF_DOB", "").strip()
    dd = mm = yyyy = ""
    if dob:
        dd, mm, yyyy = (dob.replace("/", "-").split("-") + ["", "", ""])[:3]
        suffixes += [dd + mm, dd + mm + yyyy[-2:]]
    suffixes += _env_list("PDF_CARDS")
    suffixes += [m[-4:] for m in _env_list("PDF_MOBILE")]

    candidates = [n + s for n, s in itertools.product(name4s, suffixes)]
    if dob:
        candidates += [dd + mm + yyyy, dd + mm + yyyy[-2:]]
        candidates += [m[-5:] + dd + mm + yyyy[-2:] for m in _env_list("PDF_MOBILE")]  # SBI account
        candidates += [dd + mm + c for c in _env_list("PDF_CARDS")]  # SBI Card: DDMMYYYY? / DDMM + card
        candidates += [dd + mm + yyyy + c for c in _env_list("PDF_CARDS")]
    candidates += _env_list("PDF_PASSWORDS")
    return list(dict.fromkeys(candidates))
