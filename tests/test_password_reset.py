"""Forgot password and reset password with an emailed 6-digit code."""
import time

from tests.conftest import assert_oauth_error, assert_problem, emailed_code

EMAIL = "salma@example.com"


def _forgot(anon, email=EMAIL):
    return anon.post("/auth/forgot-password", json={"email": email})


def _reset(anon, code, password="NewPassw0rd9", email=EMAIL):
    return anon.post("/auth/reset-password", json={"email": email, "code": code, "newPassword": password})


def _service(app):
    return app.extensions["verification_service"]


def test_forgot_password_emails_a_code(app, anon, register):
    register()
    r = _forgot(anon)
    assert r.status_code == 202
    mail = app.extensions["mailer"].latest(EMAIL)
    assert "reset" in mail.subject.lower() and emailed_code(app, EMAIL) not in r.get_data(as_text=True)


def test_forgot_password_answers_identically_for_unknown_emails_and_sends_nothing(app, anon, register):
    register()
    known, unknown = _forgot(anon), _forgot(anon, "ghost@example.com")
    assert known.status_code == unknown.status_code == 202 and known.json == unknown.json
    assert app.extensions["mailer"].latest("ghost@example.com") is None


def test_forgot_password_validates_the_email(anon):
    assert_problem(anon.post("/auth/forgot-password", json={"email": "nope"}), 422, "validation-failed")
    assert_problem(anon.post("/auth/forgot-password", json={}), 422, "validation-failed")


def test_asking_twice_quickly_sends_only_one_email(app, anon, register):
    register()
    before = len(app.extensions["mailer"].outbox)
    _forgot(anon)
    _forgot(anon)
    assert len(app.extensions["mailer"].outbox) == before + 1


def test_reset_changes_the_password(app, anon, register, login):
    register()
    _forgot(anon)
    r = _reset(anon, emailed_code(app, EMAIL))
    assert r.status_code == 200
    assert_oauth_error(login(EMAIL, "Passw0rdOK"), 400, "invalid_grant")  # old password is dead
    assert login(EMAIL, "NewPassw0rd9").status_code == 200


def test_reset_signs_out_every_device(app, anon, register, login, token_post):
    register()
    old = login(EMAIL, "Passw0rdOK").json
    _forgot(anon)
    _reset(anon, emailed_code(app, EMAIL))
    r = token_post({"grant_type": "refresh_token", "refresh_token": old["refresh_token"]})
    assert_oauth_error(r, 400, "invalid_grant")


def test_reset_code_works_only_once(app, anon, register):
    register()
    _forgot(anon)
    code = emailed_code(app, EMAIL)
    assert _reset(anon, code).status_code == 200
    assert_problem(_reset(anon, code, "Another1Pass"), 400, "invalid-code")


def test_wrong_code_and_unknown_email_look_the_same(app, anon, register):
    register()
    _forgot(anon)
    good = emailed_code(app, EMAIL)
    bad = "000000" if good != "000000" else "111111"
    a = assert_problem(_reset(anon, bad), 400, "invalid-code")
    b = assert_problem(_reset(anon, bad, email="ghost@example.com"), 400, "invalid-code")
    assert a["detail"] == b["detail"]


def test_five_wrong_guesses_lock_the_reset_code(app, anon, register, login):
    register()
    _forgot(anon)
    good = emailed_code(app, EMAIL)
    bad = "000000" if good != "000000" else "111111"
    for _ in range(5):
        assert _reset(anon, bad).status_code == 400
    assert_problem(_reset(anon, good), 400, "invalid-code")
    assert login(EMAIL, "Passw0rdOK").status_code == 200  # password untouched


def test_expired_reset_code_is_rejected(app, anon, register):
    register()
    _forgot(anon)
    code = emailed_code(app, EMAIL)
    _service(app).clock = lambda: time.time() + 10 * 60 + 5
    assert_problem(_reset(anon, code), 400, "invalid-code")


def test_new_password_must_be_strong(app, anon, register):
    register()
    _forgot(anon)
    code = emailed_code(app, EMAIL)
    for weak in ("short1", "onlyletters", "12345678"):
        body = assert_problem(_reset(anon, code, weak), 422, "validation-failed")
        assert "newPassword" in {e["field"] for e in body["errors"]}
    assert _reset(anon, code).status_code == 200  # a weak try did not use up the code


def test_reset_also_verifies_an_unverified_account(app, anon, register, login):
    register(verify=False)
    _service(app).clock = lambda: time.time() + 120  # past the cooldown
    _forgot(anon)
    assert _reset(anon, emailed_code(app, EMAIL)).status_code == 200
    assert login(EMAIL, "NewPassw0rd9").status_code == 200


def test_the_admin_can_reset_too(app, anon, login):
    from tests.conftest import ADMIN_EMAIL
    _forgot(anon, ADMIN_EMAIL)
    assert _reset(anon, emailed_code(app, ADMIN_EMAIL), "Adm1nNewPass", ADMIN_EMAIL).status_code == 200
    assert login(ADMIN_EMAIL, "Adm1nNewPass").status_code == 200
