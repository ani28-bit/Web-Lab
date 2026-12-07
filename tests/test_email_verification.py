"""Registration sends a 6-digit code by email; the account cannot sign in until it is entered."""
import logging
import re
import time

from app import create_app
from tests.conftest import (
    PUBLIC_CLIENT_ID, REDIRECT_URI, assert_oauth_error, assert_problem, base_settings, emailed_code,
)

EMAIL = "salma@example.com"


def _verify(anon, code, email=EMAIL):
    return anon.post("/auth/verify-email", json={"email": email, "code": code})


def _service(app):
    return app.extensions["verification_service"]


def test_register_emails_a_six_digit_code_and_returns_it_nowhere_else(app, register):
    r = register(verify=False)
    assert r.status_code == 201 and r.json["emailVerified"] is False
    mail = app.extensions["mailer"].latest(EMAIL)
    assert mail is not None and re.search(r"\b\d{6}\b", mail.body)
    assert emailed_code(app, EMAIL) not in r.get_data(as_text=True)  # the API response never carries it


def test_unverified_account_cannot_sign_in_with_the_password_grant(register, login):
    register(verify=False)
    body = assert_oauth_error(login(EMAIL, "Passw0rdOK"), 400, "invalid_grant")
    assert "not verified" in body["error_description"]


def test_wrong_password_on_an_unverified_account_does_not_reveal_it_is_unverified(register, login):
    register(verify=False)
    body = assert_oauth_error(login(EMAIL, "WrongPass1"), 400, "invalid_grant")
    assert body["error_description"] == "Invalid username or password"


def test_unverified_account_cannot_sign_in_through_the_browser_form(register, authorize):
    register(verify=False)
    out = authorize(EMAIL, "Passw0rdOK", client_id=PUBLIC_CLIENT_ID, redirect_uri=REDIRECT_URI)
    assert out["response"].status_code == 403 and out["code"] is None
    assert "not verified" in out["response"].get_data(as_text=True)


def test_verifying_unlocks_sign_in(app, anon, register, login):
    register(verify=False)
    r = _verify(anon, emailed_code(app, EMAIL))
    assert r.status_code == 200 and r.json["emailVerified"] is True
    tokens = login(EMAIL, "Passw0rdOK")
    assert tokens.status_code == 200
    me = anon.get("/auth/me", headers={"Authorization": f"Bearer {tokens.json['access_token']}"})
    assert me.json["emailVerified"] is True


def test_the_code_works_only_once(app, anon, register):
    register(verify=False)
    code = emailed_code(app, EMAIL)
    assert _verify(anon, code).status_code == 200
    assert_problem(_verify(anon, code), 400, "invalid-code")


def test_wrong_code_and_unknown_email_give_the_same_error(app, anon, register):
    register(verify=False)
    good = emailed_code(app, EMAIL)
    bad = "000000" if good != "000000" else "111111"
    a = assert_problem(_verify(anon, bad), 400, "invalid-code")
    b = assert_problem(_verify(anon, bad, email="ghost@example.com"), 400, "invalid-code")
    assert a["detail"] == b["detail"]


def test_malformed_code_is_a_validation_error(anon):
    for code in ("12345", "1234567", "abcdef", 123456, None):
        r = anon.post("/auth/verify-email", json={"email": EMAIL, "code": code})
        assert_problem(r, 422, "validation-failed")


def test_five_wrong_guesses_kill_the_code_even_for_the_right_one(app, anon, register):
    register(verify=False)
    good = emailed_code(app, EMAIL)
    bad = "000000" if good != "000000" else "111111"
    for _ in range(5):
        assert _verify(anon, bad).status_code == 400
    assert_problem(_verify(anon, good), 400, "invalid-code")


def test_expired_code_is_rejected(app, anon, register):
    register(verify=False)
    code = emailed_code(app, EMAIL)
    _service(app).clock = lambda: time.time() + 10 * 60 + 5
    assert_problem(_verify(anon, code), 400, "invalid-code")


def test_code_is_stored_hashed(app, register):
    register(verify=False)
    stored = _service(app).codes.get("verify_email", EMAIL)
    assert emailed_code(app, EMAIL) not in stored.code_hash and len(stored.code_hash) == 64


def test_a_password_reset_code_cannot_verify_an_email(app, anon, register):
    register(verify=False)
    _service(app).clock = lambda: time.time() + 1000  # past the resend cooldown
    anon.post("/auth/forgot-password", json={"email": EMAIL})
    reset_code = emailed_code(app, EMAIL)
    verify_code = [m for m in app.extensions["mailer"].outbox if "Verify" in m.subject][0].body
    if reset_code in verify_code:  # 1-in-a-million collision: nothing to prove
        return
    assert_problem(_verify(anon, reset_code), 400, "invalid-code")


# ---- resending -----------------------------------------------------------------------
def test_resend_sends_a_new_code_that_replaces_the_old_one(app, anon, register):
    register(verify=False)
    first = emailed_code(app, EMAIL)
    _service(app).clock = lambda: time.time() + 120  # past the cooldown
    r = anon.post("/auth/resend-verification", json={"email": EMAIL})
    assert r.status_code == 202
    assert len(app.extensions["mailer"].outbox) == 2
    second = emailed_code(app, EMAIL)
    if first != second:
        assert _verify(anon, first).status_code == 400  # old code is dead
    assert _verify(anon, second).status_code == 200


def test_resend_too_soon_sends_nothing(app, anon, register):
    register(verify=False)
    anon.post("/auth/resend-verification", json={"email": EMAIL})
    assert len(app.extensions["mailer"].outbox) == 1


def test_resend_never_reveals_whether_the_account_exists(app, anon, register):
    register(verify=False)
    known = anon.post("/auth/resend-verification", json={"email": EMAIL})
    unknown = anon.post("/auth/resend-verification", json={"email": "ghost@example.com"})
    assert known.status_code == unknown.status_code == 202 and known.json == unknown.json
    assert app.extensions["mailer"].latest("ghost@example.com") is None


def test_resend_for_a_verified_account_sends_nothing(app, anon, register):
    register()  # verified
    before = len(app.extensions["mailer"].outbox)
    _service(app).clock = lambda: time.time() + 120
    anon.post("/auth/resend-verification", json={"email": EMAIL})
    assert len(app.extensions["mailer"].outbox) == before


def test_a_mail_failure_does_not_break_registration_and_allows_an_immediate_retry(app, anon):
    service = _service(app)
    working = service.mailer

    class BrokenMailer:
        def send(self, *args):
            raise OSError("smtp down")
    service.mailer = BrokenMailer()
    r = anon.post("/auth/register", json={"name": "S", "email": EMAIL, "password": "Passw0rdOK"})
    assert r.status_code == 201  # the account exists; the user can ask for another code
    service.mailer = working
    assert anon.post("/auth/resend-verification", json={"email": EMAIL}).status_code == 202
    assert working.latest(EMAIL) is not None  # the failed send left no cooldown behind


def test_seeded_admin_is_already_verified(client):
    users = client.get("/users").json["items"]
    assert [u["emailVerified"] for u in users if u["role"] == "admin"] == [True]


def test_logs_never_contain_codes_or_emails(app, anon, register, caplog):
    caplog.set_level(logging.DEBUG, logger="app")
    register(email="private.person@example.com", verify=False)
    code = emailed_code(app, "private.person@example.com")
    anon.post("/auth/verify-email", json={"email": "private.person@example.com", "code": code})
    anon.post("/auth/forgot-password", json={"email": "private.person@example.com"})
    text = "\n".join(caplog.messages)
    assert code not in text and "private.person@example.com" not in text


def test_an_old_sqlite_database_is_migrated_and_its_accounts_stay_usable(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE students (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE);
        CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL, role TEXT NOT NULL, student_id INTEGER);
        INSERT INTO users (name, email, password_hash, role) VALUES ('Old', 'old@example.com', 'x', 'student');
    """)
    conn.commit()
    conn.close()
    app = create_app(base_settings(STORAGE="sqlite", DATABASE_PATH=str(path)))
    assert app.extensions["auth_service"].users.find_by_email("old@example.com").email_verified is True
