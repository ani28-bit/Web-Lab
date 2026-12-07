"""Mail backend settings, the SMTP sender (with a fake server) and the dev outbox."""
import smtplib

import pytest

from app import create_app
from app.config import Config, ConfigError
from app.services.mail_service import MailError, SmtpMailSender
from tests.conftest import base_settings


def test_production_refuses_console_and_memory_mail():
    for backend in ("console", "memory"):
        with pytest.raises(ConfigError):
            Config(base_settings(APP_ENV="production", JWT_SECRET="r" * 48, ADMIN_PASSWORD="Str0ng!Real#Pass",
                                 MAIL_BACKEND=backend))


@pytest.mark.parametrize("overrides", [
    {"MAIL_BACKEND": "pigeon"},
    {"MAIL_BACKEND": "smtp"},                                              # no host
    {"MAIL_BACKEND": "smtp", "SMTP_HOST": "h", "SMTP_USERNAME": "u"},      # username without password
    {"MAIL_BACKEND": "smtp", "SMTP_HOST": "h", "SMTP_SECURITY": "carrier"},
    {"CODE_RESEND_SECONDS": "0"},
    {"VERIFICATION_CODE_MINUTES": "x"},
])
def test_bad_mail_settings_stop_the_app(overrides):
    with pytest.raises(ConfigError):
        Config(base_settings(**overrides))


def test_dev_outbox_exists_only_with_the_memory_backend(anon):
    assert anon.get("/dev/outbox").status_code == 200
    console_app = create_app(base_settings(MAIL_BACKEND="console"))
    assert console_app.test_client().get("/dev/outbox").status_code == 404


def test_dev_outbox_lists_mail_for_one_address(anon, register):
    register(verify=False)
    body = anon.get("/dev/outbox?to=SALMA@example.com").json
    assert body["count"] == 1 and body["items"][0]["to"] == "salma@example.com"
    assert anon.get("/dev/outbox?to=other@example.com").json["count"] == 0


class FakeSmtp:
    calls = []
    fail = False

    def __init__(self, host, port, timeout=None, context=None):
        FakeSmtp.calls.append(("connect", host, port))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context=None):
        FakeSmtp.calls.append(("starttls",))

    def login(self, user, password):
        FakeSmtp.calls.append(("login", user))

    def send_message(self, message):
        if FakeSmtp.fail:
            raise smtplib.SMTPException("secret server text")
        FakeSmtp.calls.append(("send", message["To"], message["Subject"], message.get_content()))


def test_smtp_sender_uses_starttls_login_and_sends(monkeypatch):
    FakeSmtp.calls, FakeSmtp.fail = [], False
    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)
    SmtpMailSender("smtp.example.com", 587, "user", "pw", "starttls", "me@example.com").send("a@b.co", "Hi", "Code 123456")
    assert [c[0] for c in FakeSmtp.calls] == ["connect", "starttls", "login", "send"]
    assert FakeSmtp.calls[-1][1:3] == ("a@b.co", "Hi") and "123456" in FakeSmtp.calls[-1][3]


def test_smtp_failure_becomes_a_mail_error_without_server_text(monkeypatch):
    FakeSmtp.calls, FakeSmtp.fail = [], True
    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)
    with pytest.raises(MailError) as err:
        SmtpMailSender("h", 25, "", "", "none", "me@example.com").send("a@b.co", "Hi", "x")
    assert "secret server text" not in str(err.value)
    FakeSmtp.fail = False
