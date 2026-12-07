import pytest

from app import create_app
from app.config import Config, ConfigError
from tests.conftest import CLIENT_ID as CLIENT_ID_SAME
from tests.conftest import base_settings


def test_defaults(monkeypatch):
    for name in ("APP_ENV", "LOG_LEVEL", "MAX_SEATS", "MAX_BODY_BYTES"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("JWT_SECRET", "s" * 40)
    monkeypatch.setenv("OAUTH_CLIENT_SECRET", "c" * 20)
    for name in ("OAUTH_REDIRECT_URIS", "OAUTH_CLIENT_ID", "AUTH_CODE_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    c = Config()
    assert (c.APP_ENV, c.LOG_LEVEL, c.MAX_SEATS) == ("development", "INFO", 200)
    assert (c.ACCESS_TOKEN_MINUTES, c.REFRESH_TOKEN_DAYS, c.STORAGE) == (15, 7, "memory")
    assert (c.OAUTH_CLIENT_ID, c.OAUTH_PUBLIC_CLIENT_ID, c.AUTH_CODE_SECONDS) == ("enrollment-postman", "enrollment-public", 60)
    assert "https://oauth.pstmn.io/v1/callback" in c.OAUTH_REDIRECT_URIS


def test_environment_variables_are_read(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "s" * 40)
    monkeypatch.setenv("OAUTH_CLIENT_SECRET", "c" * 20)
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
    app = create_app(base_settings(APP_ENV="production", JWT_SECRET="r" * 48, ADMIN_PASSWORD="Str0ng!Real#Pass",
                                    MAIL_BACKEND="smtp", SMTP_HOST="smtp.example.com"))
    assert app.extensions["config"].APP_ENV == "production"


@pytest.mark.parametrize("overrides, why", [
    ({"OAUTH_CLIENT_SECRET": ""}, "missing client secret"),
    ({"OAUTH_CLIENT_SECRET": "short"}, "client secret too short"),
    ({"OAUTH_CLIENT_ID": "1bad"}, "client id must start with a letter"),
    ({"OAUTH_PUBLIC_CLIENT_ID": CLIENT_ID_SAME}, "same id twice"),
    ({"OAUTH_REDIRECT_URIS": ""}, "no redirect uri"),
    ({"OAUTH_REDIRECT_URIS": "http://evil.example/cb"}, "plain http on a real host"),
    ({"OAUTH_REDIRECT_URIS": "https://app.example/cb#frag"}, "fragment in redirect uri"),
    ({"OAUTH_REDIRECT_URIS": "not-a-url"}, "not a url"),
    ({"AUTH_CODE_SECONDS": "0"}, "code lifetime must be positive"),
    ({"APP_ENV": "production", "JWT_SECRET": "r" * 48, "ADMIN_PASSWORD": "Str0ng!Real#Pass",
      "OAUTH_CLIENT_SECRET": "change-me-postman-client-secret"}, "example client secret in production"),
])
def test_oauth_settings_fail_fast(overrides, why):
    with pytest.raises(ConfigError):
        create_app(base_settings(**overrides))


def test_localhost_http_redirect_is_allowed():
    cfg = Config(base_settings(OAUTH_REDIRECT_URIS="http://localhost:3000/cb, http://127.0.0.1:8080/cb, https://app.example/cb"))
    assert len(cfg.OAUTH_REDIRECT_URIS) == 3
