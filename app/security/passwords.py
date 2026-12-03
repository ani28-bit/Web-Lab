"""Password hashing. Never store or log a plain password."""
import secrets

from werkzeug.security import check_password_hash, generate_password_hash


class PasswordHasher:
    def __init__(self, method="scrypt"):
        self.method = method
        generate_password_hash("probe", method=method)  # fail fast on an invalid method
        # Hash of a random value: checked when the email is unknown, so a
        # failed login takes about the same time either way.
        self._dummy_hash = generate_password_hash(secrets.token_urlsafe(16), method=method)

    def hash(self, password):
        return generate_password_hash(password, method=self.method)

    def verify(self, password_hash, password):
        return check_password_hash(password_hash, password)

    def verify_unknown_user(self, password):
        check_password_hash(self._dummy_hash, password)
        return False
