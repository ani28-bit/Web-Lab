"""POST /oauth/token and /oauth/revoke: password, client_credentials and refresh_token grants."""
import logging
import time

import jwt
import pytest

from tests.conftest import (ADMIN_EMAIL, ADMIN_PASSWORD, CLIENT_ID, CLIENT_SECRET, JWT_SECRET,
                            PUBLIC_CLIENT_ID, assert_oauth_error, basic, bearer)

STUDENT = ("salma@example.com", "Passw0rdOK")
ALL_ADMIN_SCOPES = {"profile", "courses:read", "courses:write", "students:read", "students:write",
                    "enrollments:read", "enrollments:write", "users:read"}
STUDENT_SCOPES = {"profile", "courses:read", "students:read", "enrollments:read", "enrollments:write"}


# ------------------------------------------------------------ password grant
def test_password_grant_returns_a_standard_token_response(login):
    r = login(ADMIN_EMAIL, ADMIN_PASSWORD)
    assert r.status_code == 200
    assert r.mimetype == "application/json"
    assert r.json["token_type"] == "Bearer"
    assert r.json["expires_in"] == 15 * 60
    assert r.json["access_token"] and r.json["refresh_token"]
    assert r.headers["Cache-Control"] == "no-store" and r.headers["Pragma"] == "no-cache"


def test_client_may_authenticate_in_the_body_instead_of_basic(token_post):
    r = token_post({"grant_type": "password", "username": ADMIN_EMAIL, "password": ADMIN_PASSWORD,
                    "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}, auth=None)
    assert r.status_code == 200


def test_username_is_case_insensitive(register, login):
    register()
    assert login("SALMA@Example.com", "Passw0rdOK").status_code == 200


def test_wrong_password_and_unknown_user_look_identical(register, login):
    register()
    wrong = assert_oauth_error(login(STUDENT[0], "WrongPass1"), 400, "invalid_grant")
    unknown = assert_oauth_error(login("nobody@example.com", "WrongPass1"), 400, "invalid_grant")
    assert wrong["error_description"] == unknown["error_description"] == "Invalid username or password"


def test_missing_username_or_password_is_invalid_request(token_post):
    assert_oauth_error(token_post({"grant_type": "password", "username": "a@b.co"}), 400, "invalid_request")
    assert_oauth_error(token_post({"grant_type": "password", "password": "x"}), 400, "invalid_request")


def test_a_token_request_with_no_client_identification_is_invalid_client(login):
    assert_oauth_error(login(ADMIN_EMAIL, ADMIN_PASSWORD, auth=None), 401, "invalid_client")


def test_public_client_id_alone_is_not_enough_for_password_grant(token_post):
    r = token_post({"grant_type": "password", "username": ADMIN_EMAIL, "password": ADMIN_PASSWORD,
                    "client_id": PUBLIC_CLIENT_ID}, auth=None)
    assert_oauth_error(r, 400, "unauthorized_client")


# ------------------------------------------------------------ client authentication
@pytest.mark.parametrize("auth", [
    basic(CLIENT_ID, "wrong-secret"), basic("nobody", CLIENT_SECRET), basic(CLIENT_ID, ""),
    {"Authorization": "Basic !!!not-base64!!!"}, None,
])
def test_bad_client_authentication_is_401_invalid_client(token_post, auth):
    r = token_post({"grant_type": "client_credentials"}, auth=auth)
    assert_oauth_error(r, 401, "invalid_client")
    assert r.headers["WWW-Authenticate"].startswith("Basic")


# ------------------------------------------------------------ malformed requests
def test_grant_type_is_required(token_post):
    assert_oauth_error(token_post({}), 400, "invalid_request")


@pytest.mark.parametrize("grant", ["implicit", "magic", "urn:ietf:params:oauth:grant-type:device_code"])
def test_unsupported_grant_types(token_post, grant):
    assert_oauth_error(token_post({"grant_type": grant}), 400, "unsupported_grant_type")


def test_json_body_is_not_accepted_on_the_token_endpoint(anon):
    r = anon.post("/oauth/token", json={"grant_type": "client_credentials"}, headers=basic())
    assert_oauth_error(r, 400, "invalid_request")  # RFC 6749 requires form encoding


# ------------------------------------------------------------ scopes
def test_admin_gets_every_scope_by_default(login):
    assert set(login(ADMIN_EMAIL, ADMIN_PASSWORD).json["scope"].split()) == ALL_ADMIN_SCOPES


def test_student_gets_only_what_the_student_role_allows(register, login):
    register()
    assert set(login(*STUDENT).json["scope"].split()) == STUDENT_SCOPES


def test_scope_is_cut_down_to_the_role(register, login):
    register()
    r = login(*STUDENT, scope="profile courses:read courses:write users:read")
    assert r.status_code == 200
    assert r.json["scope"].split() == ["profile", "courses:read"]  # admin scopes dropped


def test_a_narrow_request_gets_a_narrow_token(login):
    assert login(ADMIN_EMAIL, ADMIN_PASSWORD, scope="profile").json["scope"] == "profile"


def test_asking_only_for_forbidden_scopes_fails(register, login):
    register()
    assert_oauth_error(login(*STUDENT, scope="courses:write"), 400, "invalid_scope")


def test_unknown_scope_fails(login):
    assert_oauth_error(login(ADMIN_EMAIL, ADMIN_PASSWORD, scope="profile root"), 400, "invalid_scope")


# ------------------------------------------------------------ the access token itself
def test_access_token_follows_the_jwt_profile(register, login):
    register()
    body = login(*STUDENT).json
    header = jwt.get_unverified_header(body["access_token"])
    claims = jwt.decode(body["access_token"], JWT_SECRET, algorithms=["HS256"],
                        audience="enrollment-api", issuer="enrollment-api")
    assert header["typ"] == "at+jwt" and header["alg"] == "HS256"
    assert claims["client_id"] == CLIENT_ID
    assert set(claims["scope"].split()) == STUDENT_SCOPES
    assert claims["exp"] - claims["iat"] == 15 * 60
    assert claims["sub"].isdigit()
    assert "salma" not in str(claims) and "Passw0rd" not in str(claims)  # no personal data inside


def test_every_token_is_unique(register, login):
    register()
    a, b = login(*STUDENT).json, login(*STUDENT).json
    assert a["access_token"] != b["access_token"] and a["refresh_token"] != b["refresh_token"]


# ------------------------------------------------------------ client_credentials
def test_client_credentials_gives_a_read_only_token_without_refresh(token_post):
    r = token_post({"grant_type": "client_credentials"})
    assert r.status_code == 200
    assert r.json["scope"] == "courses:read"
    assert "refresh_token" not in r.json
    claims = jwt.decode(r.json["access_token"], JWT_SECRET, algorithms=["HS256"],
                        audience="enrollment-api", issuer="enrollment-api")
    assert claims["sub"] == f"client:{CLIENT_ID}"


@pytest.mark.parametrize("scope", ["courses:write", "profile", "courses:read students:read"])
def test_client_credentials_refuses_user_scopes(token_post, scope):
    assert_oauth_error(token_post({"grant_type": "client_credentials", "scope": scope}), 400, "invalid_scope")


def test_public_clients_cannot_use_client_credentials(token_post):
    r = token_post({"grant_type": "client_credentials", "client_id": PUBLIC_CLIENT_ID}, auth=None)
    assert_oauth_error(r, 400, "unauthorized_client")


# ------------------------------------------------------------ refresh_token grant
def refresh(token_post, refresh_token, **extra):
    return token_post({"grant_type": "refresh_token", "refresh_token": refresh_token, **extra})


def test_refresh_returns_new_tokens_that_work(register, login, token_post, anon):
    register()
    first = login(*STUDENT).json
    r = refresh(token_post, first["refresh_token"])
    assert r.status_code == 200
    assert r.json["refresh_token"] != first["refresh_token"]  # rotated
    assert r.json["scope"] == first["scope"]
    me = anon.get("/auth/me", headers=bearer(r.json["access_token"]))
    assert me.status_code == 200 and me.json["email"] == "salma@example.com"


def test_reusing_an_old_refresh_token_kills_the_whole_family(register, login, token_post, caplog):
    caplog.set_level(logging.WARNING, logger="app")
    register()
    first = login(*STUDENT).json
    second = refresh(token_post, first["refresh_token"]).json
    assert_oauth_error(refresh(token_post, first["refresh_token"]), 400, "invalid_grant")  # replay!
    assert_oauth_error(refresh(token_post, second["refresh_token"]), 400, "invalid_grant")  # family revoked
    assert any("reuse detected" in m for m in caplog.messages)


def test_refresh_can_narrow_but_never_widen_scope(register, login, token_post):
    register()
    first = login(*STUDENT, scope="profile courses:read").json
    assert_oauth_error(refresh(token_post, first["refresh_token"], scope="profile courses:write"),
                       400, "invalid_scope")
    narrowed = refresh(token_post, first["refresh_token"], scope="profile")
    assert narrowed.status_code == 200 and narrowed.json["scope"] == "profile"


def test_refresh_token_belongs_to_one_client(register, login, token_post):
    register()
    first = login(*STUDENT).json
    r = token_post({"grant_type": "refresh_token", "refresh_token": first["refresh_token"],
                    "client_id": PUBLIC_CLIENT_ID}, auth=None)
    assert_oauth_error(r, 400, "invalid_grant")


@pytest.mark.parametrize("token", ["garbage", "a" * 200])
def test_unknown_refresh_token(token_post, token):
    assert_oauth_error(refresh(token_post, token), 400, "invalid_grant")


def test_refresh_token_is_required(token_post):
    assert_oauth_error(token_post({"grant_type": "refresh_token"}), 400, "invalid_request")


def test_expired_refresh_token(app, register, login, token_post):
    register()
    first = login(*STUDENT).json
    app.extensions["oauth_service"].clock = lambda: time.time() + 8 * 86400  # 8 days later
    assert_oauth_error(refresh(token_post, first["refresh_token"]), 400, "invalid_grant")


def test_refresh_fails_after_the_account_is_deleted(client, register, login, token_post):
    user = register().json
    first = login(*STUDENT).json
    client.delete(f"/students/{user['studentId']}")
    assert_oauth_error(refresh(token_post, first["refresh_token"]), 400, "invalid_grant")


def test_refresh_tokens_are_stored_hashed(app, register, login):
    user = register().json
    raw = login(*STUDENT).json["refresh_token"]
    stored = app.extensions["oauth_service"].refresh_tokens.list_for_user(user["id"])
    assert stored and all(t.token_hash != raw and raw not in str(t) for t in stored)


# ------------------------------------------------------------ revoke (RFC 7009)
def revoke(anon, token, auth="default"):
    return anon.post("/oauth/revoke", data={"token": token}, headers=basic() if auth == "default" else (auth or {}))


def test_revoke_kills_the_refresh_token(anon, register, login, token_post):
    register()
    tokens = login(*STUDENT).json
    r = revoke(anon, tokens["refresh_token"])
    assert r.status_code == 200 and r.data == b""
    assert_oauth_error(refresh(token_post, tokens["refresh_token"]), 400, "invalid_grant")


def test_revoke_always_answers_200_even_for_unknown_tokens(anon):
    assert revoke(anon, "never-existed").status_code == 200
    assert anon.post("/oauth/revoke", data={}, headers=basic()).status_code == 200


def test_revoke_needs_client_authentication(anon, register, login):
    register()
    tokens = login(*STUDENT).json
    assert revoke(anon, tokens["refresh_token"], auth=basic(CLIENT_ID, "wrong")).status_code == 401
    assert revoke(anon, tokens["refresh_token"], auth=None).status_code == 401


def test_a_client_cannot_revoke_another_clients_token(anon, register, login, token_post):
    register()
    tokens = login(*STUDENT).json
    other = anon.post("/oauth/revoke", data={"token": tokens["refresh_token"], "client_id": PUBLIC_CLIENT_ID})
    assert other.status_code == 200  # public client sends no secret: it is allowed to ask...
    assert refresh(token_post, tokens["refresh_token"]).status_code == 200  # ...but nothing was revoked


def test_revoking_a_refresh_token_does_not_cancel_an_access_token_already_issued(anon, register, login):
    """Access tokens are self-contained JWTs: they live until they expire (15 min).
    That is why they are short-lived. Revocation stops *new* tokens being created."""
    register()
    tokens = login(*STUDENT).json
    revoke(anon, tokens["refresh_token"])
    assert anon.get("/auth/me", headers=bearer(tokens["access_token"])).status_code == 200


# ------------------------------------------------------------ logging hygiene
def test_logs_never_contain_secrets_tokens_or_emails(register, login, token_post, caplog):
    caplog.set_level(logging.DEBUG, logger="app")
    register(email="private.person@example.com", password="Sup3rSecretPw")
    tokens = login("private.person@example.com", "Sup3rSecretPw").json
    login("private.person@example.com", "WrongPassw0rd")
    refresh(token_post, tokens["refresh_token"])
    token_post({"grant_type": "client_credentials"}, auth=basic(CLIENT_ID, "wrong-client-secret"))
    text = "\n".join(caplog.messages)
    for secret in ("Sup3rSecretPw", "WrongPassw0rd", tokens["access_token"], tokens["refresh_token"],
                   "private.person@example.com", CLIENT_SECRET, "wrong-client-secret"):
        assert secret not in text
    assert "token issued" in text and "password grant failed" in text
