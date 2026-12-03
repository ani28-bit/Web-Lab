"""Registration, login, refresh and token checking."""
import logging
from datetime import datetime, timedelta, timezone

import jwt
import pytest

from tests.conftest import ADMIN_EMAIL, ADMIN_PASSWORD, JWT_SECRET, assert_problem, bearer


def forge(secret=JWT_SECRET, algorithm="HS256", **claims):
    """Build a token by hand, to test what the server must reject."""
    now = datetime.now(timezone.utc)
    payload = {"iss": "enrollment-api", "sub": "1", "type": "access", "iat": now,
               "exp": now + timedelta(minutes=5)}
    payload.update(claims)
    return jwt.encode(payload, secret, algorithm=algorithm)


# ---------------------------------------------------------------- register
def test_register_creates_a_student_account(register, client):
    r = register()
    assert r.status_code == 201
    assert r.headers["Location"] == f"/users/{r.json['id']}"
    assert r.json["email"] == "salma@example.com"
    assert r.json["role"] == "student"
    assert r.json["studentId"] is not None
    assert "password" not in r.json and "passwordHash" not in r.json and "password_hash" not in r.json
    # a linked student profile was created too
    profile = client.get(f"/students/{r.json['studentId']}")
    assert profile.status_code == 200 and profile.json["email"] == "salma@example.com"


def test_client_cannot_choose_their_own_role(register):
    r = register()  # baseline
    assert r.json["role"] == "student"


def test_role_field_in_the_request_is_ignored(anon):
    r = anon.post("/auth/register", json={"name": "Evil", "email": "evil@example.com",
                                          "password": "Passw0rdOK", "role": "admin"})
    assert r.status_code == 201 and r.json["role"] == "student"


def test_email_is_normalised_and_duplicates_conflict(register):
    assert register(email="  Salma@Example.COM ").json["email"] == "salma@example.com"
    assert_problem(register(email="salma@example.com"), 409, "conflict")


def test_register_conflicts_with_existing_student_profile_and_admin(client, register):
    client.post("/students", json={"name": "Imported", "email": "imported@example.com"})
    assert_problem(register(email="imported@example.com"), 409, "conflict")
    assert_problem(register(email=ADMIN_EMAIL), 409, "conflict")


@pytest.mark.parametrize("payload, bad_field", [
    ({"name": "A", "email": "a@b.co", "password": "short1"}, "password"),
    ({"name": "A", "email": "a@b.co", "password": "onlyletters"}, "password"),
    ({"name": "A", "email": "a@b.co", "password": "12345678"}, "password"),
    ({"name": "A", "email": "a@b.co", "password": "a1" * 65}, "password"),
    ({"name": "A", "email": "a@b.co", "password": 12345678}, "password"),
    ({"name": "A", "email": "a@b.co"}, "password"),
    ({"name": "A", "email": "bad", "password": "Passw0rdOK"}, "email"),
    ({"name": "", "email": "a@b.co", "password": "Passw0rdOK"}, "name"),
])
def test_register_validation(anon, payload, bad_field):
    body = assert_problem(anon.post("/auth/register", json=payload), 422, "validation-failed")
    assert bad_field in {e["field"] for e in body["errors"]}


# ---------------------------------------------------------------- login
def test_login_returns_tokens_and_user(register, login):
    register()
    r = login("salma@example.com", "Passw0rdOK")
    assert r.status_code == 200
    assert r.json["tokenType"] == "Bearer"
    assert r.json["expiresIn"] == 15 * 60
    assert r.json["user"]["email"] == "salma@example.com"
    assert r.json["accessToken"] != r.json["refreshToken"]
    assert r.headers["Cache-Control"] == "no-store"


def test_login_email_is_case_insensitive(register, login):
    register()
    assert login("SALMA@example.com", "Passw0rdOK").status_code == 200


def test_access_token_claims(register, login):
    register()
    token = login("salma@example.com", "Passw0rdOK").json["accessToken"]
    claims = jwt.decode(token, JWT_SECRET, algorithms=["HS256"], issuer="enrollment-api")
    assert claims["type"] == "access" and claims["role"] == "student"
    assert claims["exp"] - claims["iat"] == 15 * 60
    assert "password" not in str(claims) and "salma" not in str(claims)  # no secrets/PII inside


def test_each_token_is_unique(register, login):
    register()
    a = login("salma@example.com", "Passw0rdOK").json["accessToken"]
    b = login("salma@example.com", "Passw0rdOK").json["accessToken"]
    assert a != b  # fresh jti every time


def test_wrong_password_and_unknown_email_look_identical(register, login):
    register()
    wrong = assert_problem(login("salma@example.com", "WrongPass1"), 401, "unauthorized")
    unknown = assert_problem(login("nobody@example.com", "WrongPass1"), 401, "unauthorized")
    assert wrong["detail"] == unknown["detail"] == "Invalid email or password"


def test_401_carries_www_authenticate_header(login):
    assert login("nobody@example.com", "x").headers["WWW-Authenticate"].startswith("Bearer")


@pytest.mark.parametrize("payload", [{}, {"email": "a@b.co"}, {"password": "x"}, {"email": "", "password": ""}])
def test_login_validation(anon, payload):
    assert_problem(anon.post("/auth/login", json=payload), 422, "validation-failed")


def test_admin_can_log_in_with_seeded_credentials(login):
    r = login(ADMIN_EMAIL, ADMIN_PASSWORD)
    assert r.status_code == 200 and r.json["user"]["role"] == "admin" and r.json["user"]["studentId"] is None


# ---------------------------------------------------------------- /auth/me and token rejection
def test_me_returns_current_user(student_session):
    r = student_session["client"].get("/auth/me")
    assert r.status_code == 200 and r.json == student_session["user"]


@pytest.mark.parametrize("header", ["", "Bearer", "Bearer   ", "Basic dXNlcjpwYXNz", "Token abc", "abc.def.ghi"])
def test_missing_or_malformed_authorization_header(anon, header):
    headers = {"Authorization": header} if header else {}
    assert_problem(anon.get("/auth/me", headers=headers), 401, "unauthorized")


def test_garbage_token_is_rejected(anon):
    body = assert_problem(anon.get("/auth/me", headers=bearer("not.a.jwt")), 401, "unauthorized")
    assert body["detail"] == "Invalid token"


def test_expired_token_is_rejected_with_a_clear_message(anon):
    token = forge(sub="1", exp=datetime.now(timezone.utc) - timedelta(seconds=5))
    body = assert_problem(anon.get("/auth/me", headers=bearer(token)), 401, "unauthorized")
    assert body["detail"] == "Token has expired"


def test_token_signed_with_another_secret_is_rejected(anon):
    token = forge(secret="another-secret-" + "y" * 40)
    assert_problem(anon.get("/auth/me", headers=bearer(token)), 401, "unauthorized")


def test_tampered_payload_is_rejected(student_session, anon):
    header, payload, signature = student_session["tokens"]["accessToken"].split(".")
    forged_payload = jwt.utils.base64url_encode(b'{"sub":"1","type":"access","iss":"enrollment-api","exp":9999999999,"iat":1}')
    token = ".".join([header, forged_payload.decode(), signature])
    assert_problem(anon.get("/auth/me", headers=bearer(token)), 401, "unauthorized")


def test_alg_none_token_is_rejected(anon):
    token = jwt.encode({"iss": "enrollment-api", "sub": "1", "type": "access",
                        "iat": datetime.now(timezone.utc), "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
                       key=None, algorithm="none")
    assert_problem(anon.get("/auth/me", headers=bearer(token)), 401, "unauthorized")


@pytest.mark.parametrize("missing", ["exp", "sub", "type", "iss", "iat"])
def test_tokens_missing_required_claims_are_rejected(anon, missing):
    now = datetime.now(timezone.utc)
    claims = {"iss": "enrollment-api", "sub": "1", "type": "access", "iat": now, "exp": now + timedelta(minutes=5)}
    del claims[missing]
    token = jwt.encode(claims, JWT_SECRET, algorithm="HS256")
    assert_problem(anon.get("/auth/me", headers=bearer(token)), 401, "unauthorized")


def test_wrong_issuer_and_non_numeric_subject_are_rejected(anon):
    assert_problem(anon.get("/auth/me", headers=bearer(forge(iss="someone-else"))), 401, "unauthorized")
    assert_problem(anon.get("/auth/me", headers=bearer(forge(sub="abc"))), 401, "unauthorized")


def test_refresh_token_cannot_be_used_as_access_token(student_session, anon):
    token = student_session["tokens"]["refreshToken"]
    body = assert_problem(anon.get("/auth/me", headers=bearer(token)), 401, "unauthorized")
    assert "Wrong token type" in body["detail"]


def test_token_of_a_deleted_account_stops_working(student_session, client, anon):
    client.delete(f"/students/{student_session['user']['studentId']}")  # also removes the login
    assert_problem(student_session["client"].get("/auth/me"), 401, "unauthorized")


# ---------------------------------------------------------------- refresh
def test_refresh_issues_a_working_access_token(student_session, anon):
    r = anon.post("/auth/refresh", json={"refreshToken": student_session["tokens"]["refreshToken"]})
    assert r.status_code == 200 and r.json["tokenType"] == "Bearer"
    me = anon.get("/auth/me", headers=bearer(r.json["accessToken"]))
    assert me.status_code == 200 and me.json["email"] == "salma@example.com"


def test_access_token_cannot_be_used_to_refresh(student_session, anon):
    body = assert_problem(anon.post("/auth/refresh", json={"refreshToken": student_session["tokens"]["accessToken"]}),
                          401, "unauthorized")
    assert "Wrong token type" in body["detail"]


def test_refresh_validation_and_garbage(anon):
    assert_problem(anon.post("/auth/refresh", json={}), 422, "validation-failed")
    assert_problem(anon.post("/auth/refresh", json={"refreshToken": "nope"}), 401, "unauthorized")


def test_expired_refresh_token_is_rejected(anon):
    token = forge(type="refresh", exp=datetime.now(timezone.utc) - timedelta(seconds=1))
    assert_problem(anon.post("/auth/refresh", json={"refreshToken": token}), 401, "unauthorized")


# ---------------------------------------------------------------- logging hygiene
def test_logs_never_contain_passwords_tokens_or_emails(app, register, login, caplog):
    caplog.set_level(logging.DEBUG, logger="app")
    register(email="private.person@example.com", password="Sup3rSecretPw")
    tokens = login("private.person@example.com", "Sup3rSecretPw").json
    login("private.person@example.com", "WrongPassw0rd")
    text = "\n".join(caplog.messages)
    for secret in ("Sup3rSecretPw", "WrongPassw0rd", tokens["accessToken"], tokens["refreshToken"],
                   "private.person@example.com"):
        assert secret not in text
    assert "login failed" in text and "login succeeded" in text
