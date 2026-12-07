"""Email verification and password reset with emailed 6-digit codes. No Flask here.

Rules:
- A code is random, lives a few minutes, works once, and is stored only as an HMAC.
- Five wrong guesses kill the code (6 digits are guessable, so guesses must be limited).
- A new code replaces the old one; asking again too soon sends nothing new.
- Asking for a code never reveals whether an email has an account (routes answer the same way).
- Resetting a password also signs the user out everywhere (all refresh tokens are revoked)."""
import hashlib
import hmac
import logging
import secrets
import time

from app.domain.verification import PURPOSE_RESET_PASSWORD, PURPOSE_VERIFY_EMAIL, OneTimeCode
from app.errors import InvalidCode

log = logging.getLogger(__name__)

MAX_WRONG_GUESSES = 5


class VerificationService:
    def __init__(self, users, codes, refresh_tokens, hasher, mailer, secret,
                 verify_minutes=10, reset_minutes=10, resend_seconds=60, clock=time.time):
        self.users, self.codes, self.refresh_tokens = users, codes, refresh_tokens
        self.hasher, self.mailer = hasher, mailer
        self._key = secret.encode("utf-8")
        self.lifetimes = {PURPOSE_VERIFY_EMAIL: verify_minutes * 60, PURPOSE_RESET_PASSWORD: reset_minutes * 60}
        self.resend_seconds = resend_seconds
        self.clock = clock

    # ------------------------------------------------------------ sending
    def send_verification(self, user):
        """Email a code that proves the user owns the address. Skips verified accounts."""
        if not user.email_verified:
            self._issue(PURPOSE_VERIFY_EMAIL, user, "Verify your email address",
                        "Welcome to the Course Enrollment API.\n\nYour verification code is: {code}\n\n"
                        "It expires in {minutes} minutes. If you did not create this account, ignore this email.")

    def resend_verification(self, email):
        user = self.users.find_by_email(email)
        if user is not None:
            self.send_verification(user)

    def forgot_password(self, email):
        user = self.users.find_by_email(email)
        if user is not None:
            self._issue(PURPOSE_RESET_PASSWORD, user, "Your password reset code",
                        "Someone asked to reset the password of your Course Enrollment account.\n\n"
                        "Your reset code is: {code}\n\nIt expires in {minutes} minutes. "
                        "If this was not you, ignore this email: your password has not changed.")

    def _issue(self, purpose, user, subject, template):
        now = self.clock()
        existing = self.codes.get(purpose, user.email)
        if existing and now - existing.sent_at < self.resend_seconds:
            return False  # too soon: keep the live code, send nothing
        code = f"{secrets.randbelow(10 ** 6):06d}"
        self.codes.put(OneTimeCode(purpose=purpose, email=user.email, code_hash=self._digest(purpose, user.email, code),
                                   expires_at=now + self.lifetimes[purpose], sent_at=now))
        try:
            self.mailer.send(user.email, subject, template.format(code=code, minutes=self.lifetimes[purpose] // 60))
        except Exception as e:  # delivery problems must not break or reveal anything to the caller
            self.codes.delete(purpose, user.email)  # nothing was delivered, so allow an immediate retry
            log.warning("email delivery failed purpose=%s user=%s reason=%s", purpose, user.id, type(e).__name__)
            return False
        log.info("%s code sent user=%s", purpose, user.id)
        return True

    # ------------------------------------------------------------ using a code
    def verify_email(self, email, code):
        self._check(PURPOSE_VERIFY_EMAIL, email, code)
        user = self.users.find_by_email(email)
        user.email_verified = True
        self.users.save(user)
        self.codes.delete(PURPOSE_VERIFY_EMAIL, email)
        log.info("email verified user=%s", user.id)
        return user

    def reset_password(self, email, code, new_password):
        self._check(PURPOSE_RESET_PASSWORD, email, code)
        user = self.users.find_by_email(email)
        user.password_hash = self.hasher.hash(new_password)
        user.email_verified = True  # the code reached this inbox, which is what verification proves
        self.users.save(user)
        self.codes.delete(PURPOSE_RESET_PASSWORD, email)
        self.codes.delete(PURPOSE_VERIFY_EMAIL, email)
        self.refresh_tokens.revoke_all_for_user(user.id)  # sign out every device
        log.info("password reset user=%s", user.id)
        return user

    def _check(self, purpose, email, code):
        """Return normally only for a correct, live code. Every failure raises the same InvalidCode."""
        record = self.codes.get(purpose, email)
        user = self.users.find_by_email(email)
        if record is None or user is None:
            hmac.compare_digest(self._digest(purpose, email, code), "0" * 64)  # similar work either way
            raise InvalidCode("The code is invalid or has expired")
        if record.expires_at <= self.clock() or record.attempts >= MAX_WRONG_GUESSES:
            self.codes.delete(purpose, email)
            raise InvalidCode("The code is invalid or has expired")
        if not hmac.compare_digest(self._digest(purpose, email, code), record.code_hash):
            record.attempts += 1
            if record.attempts >= MAX_WRONG_GUESSES:
                self.codes.delete(purpose, email)
                log.warning("code locked after too many wrong guesses purpose=%s user=%s", purpose, user.id)
            else:
                self.codes.put(record)
            raise InvalidCode("The code is invalid or has expired")

    def _digest(self, purpose, email, code):
        return hmac.new(self._key, f"{purpose}:{email}:{code}".encode("utf-8"), hashlib.sha256).hexdigest()
