import hashlib
import hmac
import secrets
import time

from werkzeug.security import generate_password_hash

from app.domain.student import Student
from app.errors import Conflict, ServiceUnavailable, Unauthorized

_VERIFICATION_TTL = 10 * 60
_RESET_TTL = 30 * 60
_MAX_VERIFICATION_ATTEMPTS = 5


class AuthService:
    def __init__(self, students, email_sender, secret_key):
        self.students = students
        self.email_sender = email_sender
        self.secret_key = secret_key.encode("utf-8")
        self.verification_codes = {}
        self.password_reset_tokens = {}

    def register(self, name, email, password):
        if self.students.find_by_email(email):
            raise Conflict(f"A student with email {email} already exists")

        student = self.students.add(
            Student(
                name=name,
                email=email,
                password_hash=generate_password_hash(password),
                is_verified=False,
            )
        )
        code = self._verification_code()
        self.verification_codes[student.id] = self._verification_record(code)
        try:
            self.email_sender.send_verification_code(email, code)
        except ServiceUnavailable:
            self.verification_codes.pop(student.id, None)
            self.students.delete(student.id)
            raise

    def resend_verification_code(self, email):
        student = self.students.find_by_email(email)
        if not student or student.is_verified:
            return

        code = self._verification_code()
        previous = self.verification_codes.get(student.id)
        self.verification_codes[student.id] = self._verification_record(code)
        try:
            self.email_sender.send_verification_code(email, code)
        except ServiceUnavailable:
            if previous is None:
                self.verification_codes.pop(student.id, None)
            else:
                self.verification_codes[student.id] = previous
            raise

    def verify_email(self, email, code):
        student = self.students.find_by_email(email)
        record = self.verification_codes.get(student.id) if student else None
        if not student or student.is_verified or not record:
            raise Unauthorized("The email or verification code is invalid or expired")

        digest, expires_at, attempts = record
        if time.time() >= expires_at:
            self.verification_codes.pop(student.id, None)
            raise Unauthorized("The email or verification code is invalid or expired")
        if not hmac.compare_digest(digest, self._code_digest(code)):
            attempts += 1
            if attempts >= _MAX_VERIFICATION_ATTEMPTS:
                self.verification_codes.pop(student.id, None)
            else:
                self.verification_codes[student.id] = (digest, expires_at, attempts)
            raise Unauthorized("The email or verification code is invalid or expired")

        student.is_verified = True
        self.students.save(student)
        self.verification_codes.pop(student.id, None)

    def request_password_reset(self, email):
        student = self.students.find_by_email(email)
        if not student or not student.is_verified:
            return

        token = secrets.token_urlsafe(32)
        token_digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        previous = self.password_reset_tokens.get(email)
        self.password_reset_tokens[email] = (
            token_digest,
            time.time() + _RESET_TTL,
        )
        try:
            self.email_sender.send_password_reset(email, token)
        except ServiceUnavailable:
            if previous is None:
                self.password_reset_tokens.pop(email, None)
            else:
                self.password_reset_tokens[email] = previous
            raise

    def reset_password(self, email, token, new_password):
        student = self.students.find_by_email(email)
        record = self.password_reset_tokens.get(email)
        if not student or not student.is_verified or not record:
            raise Unauthorized("The email or reset token is invalid or expired")

        digest, expires_at = record
        supplied_digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        if time.time() >= expires_at or not hmac.compare_digest(
            digest, supplied_digest
        ):
            if time.time() >= expires_at:
                self.password_reset_tokens.pop(email, None)
            raise Unauthorized("The email or reset token is invalid or expired")

        student.password_hash = generate_password_hash(new_password)
        self.students.save(student)
        self.password_reset_tokens.pop(email, None)

    def _code_digest(self, code):
        return hmac.new(
            self.secret_key, code.encode("utf-8"), hashlib.sha256
        ).hexdigest()

    def _verification_code(self):
        return f"{secrets.randbelow(1_000_000):06d}"

    def _verification_record(self, code):
        return (
            self._code_digest(code),
            time.time() + _VERIFICATION_TTL,
            0,
        )
