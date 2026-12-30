"""
Interactive Administrator Password Setup (Phase 21)

Prompts securely with hidden input (getpass), hashes using PBKDF2-SHA256
(260,000 iterations), and writes CONTRIB_ADMIN_PASSWORD_HASH into the
gitignored backend/.env file (never printed, committed, or logged).

Usage:
    python backend/setup_admin_password.py
"""

from __future__ import annotations

import getpass
import hashlib
import re
import secrets
from pathlib import Path

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"


def hash_password(password: str, iterations: int = 260000) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations).hex()
    return f"pbkdf2_sha256${iterations}${salt}${dk}"


def main() -> None:
    print("=== Private Administrator Password Setup ===")
    print("Input is hidden and stored only as a PBKDF2-SHA256 hash in your local .env file.")
    pw1 = getpass.getpass("Enter new admin password (min 12 characters): ")
    if len(pw1) < 12:
        print("Error: Password must be at least 12 characters long.")
        raise SystemExit(1)
    pw2 = getpass.getpass("Confirm admin password: ")
    if pw1 != pw2:
        print("Error: Passwords do not match.")
        raise SystemExit(1)

    hashed = hash_password(pw1)
    existing = ENV_PATH.read_text(encoding="utf-8") if ENV_PATH.exists() else ""
    line = f"CONTRIB_ADMIN_PASSWORD_HASH={hashed}"
    if re.search(r"^CONTRIB_ADMIN_PASSWORD_HASH=.*$", existing, flags=re.MULTILINE):
        updated = re.sub(r"^CONTRIB_ADMIN_PASSWORD_HASH=.*$", line, existing, flags=re.MULTILINE)
    else:
        sep = "" if (not existing or existing.endswith("\n")) else "\n"
        updated = f"{existing}{sep}{line}\n"
    ENV_PATH.write_text(updated, encoding="utf-8")
    print(f"Success: Password hash saved to {ENV_PATH.name} (gitignored). Restart the backend to apply.")


if __name__ == "__main__":
    main()
