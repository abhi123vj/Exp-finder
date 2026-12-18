"""Account and path configuration, read from the project's .env file."""

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_dotenv(path: Path) -> None:
    """Minimal .env reader: KEY=value lines; real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


load_dotenv(ROOT / ".env")

DB_PATH = Path(os.getenv("EXP_FINDER_DB", str(ROOT / "data" / "loans.db")))
ATTACHMENTS_DIR = Path(os.getenv("EXP_FINDER_ATTACHMENTS", str(ROOT / "data" / "attachments")))
OVERRIDES_PATH = Path(os.getenv("EXP_FINDER_OVERRIDES", str(ROOT / "overrides.json")))
MAX_ACCOUNTS = 9


@dataclass(frozen=True)
class Account:
    label: str
    email: str
    app_password: str


def load_accounts() -> list[Account]:
    """Read GMAIL_<n>_EMAIL / GMAIL_<n>_APP_PASSWORD pairs (n = 1..9)."""
    accounts = []
    for i in range(1, MAX_ACCOUNTS + 1):
        email = os.getenv(f"GMAIL_{i}_EMAIL", "").strip()
        password = os.getenv(f"GMAIL_{i}_APP_PASSWORD", "").replace(" ", "").strip()
        if email and password:
            label = os.getenv(f"GMAIL_{i}_LABEL", "").strip() or email
            accounts.append(Account(label, email, password))
    return accounts
