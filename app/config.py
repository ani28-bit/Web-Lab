"""Settings come from environment variables. Bad values fail at startup."""
import logging
import os
import re
from urllib.parse import urlparse


class ConfigError(Exception):
    pass


def _positive_int(source, name, default):
    raw = source.get(name, str(default))
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from None
    if value < 1:
        raise ConfigError(f"{name} must be at least 1, got {value}")
    return value


_CLIENT_ID = re.compile(r"^[A-Za-z][A-Za-z0-9._-]{2,63}$")


def _redirect_uris(raw):
    uris = [u.strip() for u in raw.split(",") if u.strip()]
    if not uris:
        raise ConfigError("OAUTH_REDIRECT_URIS needs at least one address")
    for uri in uris:
        parts = urlparse(uri)
        local = parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1")
        if not (parts.scheme == "https" or local) or not parts.netloc or parts.fragment:
            raise ConfigError(
                f"Redirect URI {uri!r} must be https (or http on localhost) and have no fragment")
    return uris


class Config:
    ENVIRONMENTS = ("development", "test", "production")
    STORAGES = ("memory", "sqlite")
    MAIL_BACKENDS = ("console", "smtp", "memory")
    SMTP_SECURITIES = ("starttls", "ssl", "none")

    def __init__(self, overrides=None):
        source = dict(os.environ)
        source.update({k: str(v) for k, v in (overrides or {}).items()})

        self.APP_ENV = source.get("APP_ENV", "development")
        if self.APP_ENV not in self.ENVIRONMENTS:
            raise ConfigError(f"APP_ENV must be one of {self.ENVIRONMENTS}")

        self.LOG_LEVEL = source.get("LOG_LEVEL", "INFO").upper()
        if self.LOG_LEVEL not in logging.getLevelNamesMapping():
            raise ConfigError(f"LOG_LEVEL {self.LOG_LEVEL!r} is not a valid level")

        self.STORAGE = source.get("STORAGE", "memory").lower()
        if self.STORAGE not in self.STORAGES:
            raise ConfigError(f"STORAGE must be one of {self.STORAGES}")
        self.DATABASE_PATH = source.get("DATABASE_PATH", "enrollment.db")

        self.JWT_SECRET = source.get("JWT_SECRET", "")
        if len(self.JWT_SECRET) < 32:
            raise ConfigError(
                "JWT_SECRET is required and must be at least 32 characters. Generate one with: "
                'python -c "import secrets; print(secrets.token_urlsafe(48))"')
        self.ACCESS_TOKEN_MINUTES = _positive_int(source, "ACCESS_TOKEN_MINUTES", 15)
        self.REFRESH_TOKEN_DAYS = _positive_int(source, "REFRESH_TOKEN_DAYS", 7)
        self.PASSWORD_HASH_METHOD = source.get("PASSWORD_HASH_METHOD", "scrypt")

        self.AUTH_CODE_SECONDS = _positive_int(source, "AUTH_CODE_SECONDS", 60)
        self.OAUTH_CLIENT_ID = source.get("OAUTH_CLIENT_ID", "enrollment-postman")
        self.OAUTH_PUBLIC_CLIENT_ID = source.get("OAUTH_PUBLIC_CLIENT_ID", "enrollment-public")
        for name in ("OAUTH_CLIENT_ID", "OAUTH_PUBLIC_CLIENT_ID"):
            if not _CLIENT_ID.match(getattr(self, name)):
                raise ConfigError(f"{name} must start with a letter and be 3-64 letters, digits, . _ -")
        if self.OAUTH_CLIENT_ID == self.OAUTH_PUBLIC_CLIENT_ID:
            raise ConfigError("OAUTH_CLIENT_ID and OAUTH_PUBLIC_CLIENT_ID must differ")
        self.OAUTH_CLIENT_SECRET = source.get("OAUTH_CLIENT_SECRET", "")
        if len(self.OAUTH_CLIENT_SECRET) < 16:
            raise ConfigError("OAUTH_CLIENT_SECRET is required and must be at least 16 characters")
        self.OAUTH_REDIRECT_URIS = _redirect_uris(source.get(
            "OAUTH_REDIRECT_URIS", "https://oauth.pstmn.io/v1/callback,http://localhost:3000/callback"))

        self.ADMIN_EMAIL = source.get("ADMIN_EMAIL", "").strip().lower() or None
        self.ADMIN_PASSWORD = source.get("ADMIN_PASSWORD") or None
        if bool(self.ADMIN_EMAIL) != bool(self.ADMIN_PASSWORD):
            raise ConfigError("ADMIN_EMAIL and ADMIN_PASSWORD must be set together")
        if self.ADMIN_PASSWORD and len(self.ADMIN_PASSWORD) < 8:
            raise ConfigError("ADMIN_PASSWORD must be at least 8 characters")

        if self.APP_ENV == "production":  # never run with the example values
            if self.JWT_SECRET.startswith("change-me"):
                raise ConfigError("JWT_SECRET still has the example value; set a real secret")
            if self.OAUTH_CLIENT_SECRET.startswith("change-me"):
                raise ConfigError("OAUTH_CLIENT_SECRET still has the example value; set a real secret")
            if self.ADMIN_PASSWORD == "Admin#Pass123":
                raise ConfigError("ADMIN_PASSWORD still has the example value; set a real password")

        # --- email (verification and password-reset codes) ---
        self.MAIL_BACKEND = source.get("MAIL_BACKEND", "console").lower()
        if self.MAIL_BACKEND not in self.MAIL_BACKENDS:
            raise ConfigError(f"MAIL_BACKEND must be one of {self.MAIL_BACKENDS}")
        self.MAIL_FROM = source.get("MAIL_FROM", "Course Enrollment <no-reply@enrollment.local>")
        self.SMTP_HOST = source.get("SMTP_HOST", "")
        self.SMTP_PORT = _positive_int(source, "SMTP_PORT", 587)
        self.SMTP_USERNAME = source.get("SMTP_USERNAME", "")
        self.SMTP_PASSWORD = source.get("SMTP_PASSWORD", "")
        self.SMTP_SECURITY = source.get("SMTP_SECURITY", "starttls").lower()
        if self.SMTP_SECURITY not in self.SMTP_SECURITIES:
            raise ConfigError(f"SMTP_SECURITY must be one of {self.SMTP_SECURITIES}")
        if self.MAIL_BACKEND == "smtp" and not self.SMTP_HOST:
            raise ConfigError("SMTP_HOST is required when MAIL_BACKEND=smtp")
        if bool(self.SMTP_USERNAME) != bool(self.SMTP_PASSWORD):
            raise ConfigError("SMTP_USERNAME and SMTP_PASSWORD must be set together")
        if self.APP_ENV == "production" and self.MAIL_BACKEND != "smtp":
            raise ConfigError("MAIL_BACKEND must be smtp in production (console and memory expose codes)")
        self.VERIFICATION_CODE_MINUTES = _positive_int(source, "VERIFICATION_CODE_MINUTES", 10)
        self.RESET_CODE_MINUTES = _positive_int(source, "RESET_CODE_MINUTES", 10)
        self.CODE_RESEND_SECONDS = _positive_int(source, "CODE_RESEND_SECONDS", 60)

        self.MAX_SEATS = _positive_int(source, "MAX_SEATS", 200)
        self.MAX_BODY_BYTES = _positive_int(source, "MAX_BODY_BYTES", 16384)
