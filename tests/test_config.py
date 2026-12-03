import pytest

from app import create_app
from app.config import Config, ConfigError
from tests.conftest import base_settings


def test_defaults(monkeypatch):
    for name in ("APP_ENV", "LOG_LEVEL", "MAX_SEATS", "MAX_BODY_BYTES"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("JWT_SECRET", "s" * 40)
    c = Config()
    assert (c.APP_ENV, c.LOG_LEVEL, c.MAX_SEATS) == ("development", "INFO", 200)
    assert (c.ACCESS_TOKEN_MINUTES, c.REFRESH_TOKEN_DAYS, c.STORAGE) == (15, 7, "memory")


def test_environment_variables_are_read(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "s" * 40)
    monkeypatch.setenv("MAX_SEATS", "75")
    monkeypatch.setenv("LOG_LEVEL", "debug")
    c = Config()
    assert c.MAX_SEATS == 75 and c.LOG_LEVEL == "DEBUG"


def test_overrides_beat_environment(monkeypatch):
    monkeypatch.setenv("MAX_SEATS", "75")
    assert Config(base_settings(MAX_SEATS=5)).MAX_SEATS == 5


@pytest.mark.parametrize("overrides", [
    {"APP_ENV": "staging"}, {"LOG_LEVEL": "LOUD"}, {"MAX_SEATS": "many"},
    {"MAX_SEATS": "0"}, {"STORAGE": "mongo"}, {"MAX_BODY_BYTES": "-1"},
])
def test_bad_settings_fail_fast_at_startup(overrides):
    with pytest.raises(ConfigError):
        create_app(base_settings(**overrides))


@pytest.mark.parametrize("overrides, why", [
    ({"JWT_SECRET": ""}, "missing secret"),
    ({"JWT_SECRET": "short"}, "secret too short"),
    ({"ADMIN_EMAIL": ""}, "admin password without email"),
    ({"ADMIN_PASSWORD": ""}, "admin email without password"),
    ({"ADMIN_PASSWORD": "short"}, "weak admin password"),
    ({"PASSWORD_HASH_METHOD": "md5-please"}, "unknown hash method"),
    ({"APP_ENV": "production", "JWT_SECRET": "change-me-" + "x" * 30}, "example secret in production"),
    ({"APP_ENV": "production", "ADMIN_PASSWORD": "Admin#Pass123"}, "example admin password in production"),
])
def test_auth_settings_fail_fast(overrides, why):
    with pytest.raises(Exception):  # ConfigError, or ValueError from the hasher probe
        create_app(base_settings(**overrides))


def test_production_accepts_real_secrets():
    app = create_app(base_settings(APP_ENV="production", JWT_SECRET="r" * 48, ADMIN_PASSWORD="Str0ng!Real#Pass"))
    assert app.extensions["config"].APP_ENV == "production"
