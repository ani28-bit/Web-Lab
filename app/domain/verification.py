"""One-time codes that are emailed to a user: verify an address, reset a password."""
from dataclasses import dataclass

PURPOSE_VERIFY_EMAIL = "verify_email"
PURPOSE_RESET_PASSWORD = "reset_password"


@dataclass
class OneTimeCode:
    purpose: str
    email: str
    code_hash: str      # HMAC of the code: a 6-digit code must never be stored as a plain hash
    expires_at: float
    sent_at: float
    attempts: int = 0   # wrong guesses so far; the code dies after too many
