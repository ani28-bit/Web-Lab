"""Settings come from environment variables. Bad values fail at startup."""
import logging
import os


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


class Config:
    ENVIRONMENTS = ("development", "test", "production")
    STORAGES = ("memory", "sqlite")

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

        self.ADMIN_EMAIL = source.get("ADMIN_EMAIL", "").strip().lower() or None
        self.ADMIN_PASSWORD = source.get("ADMIN_PASSWORD") or None
        if bool(self.ADMIN_EMAIL) != bool(self.ADMIN_PASSWORD):
            raise ConfigError("ADMIN_EMAIL and ADMIN_PASSWORD must be set together")
        if self.ADMIN_PASSWORD and len(self.ADMIN_PASSWORD) < 8:
            raise ConfigError("ADMIN_PASSWORD must be at least 8 characters")

        if self.APP_ENV == "production":  # never run with the example values
            if self.JWT_SECRET.startswith("change-me"):
                raise ConfigError("JWT_SECRET still has the example value; set a real secret")
            if self.ADMIN_PASSWORD == "Admin#Pass123":
                raise ConfigError("ADMIN_PASSWORD still has the example value; set a real password")

        self.MAX_SEATS = _positive_int(source, "MAX_SEATS", 200)
        self.MAX_BODY_BYTES = _positive_int(source, "MAX_BODY_BYTES", 16384)
