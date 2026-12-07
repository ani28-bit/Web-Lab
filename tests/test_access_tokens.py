"""The resource server: how the API treats bearer tokens (RFC 6750)."""
from datetime import datetime, timedelta, timezone

import jwt
import pytest

from tests.conftest import CLIENT_ID, JWT_SECRET, assert_problem, bearer


def forge(user_id="1", scope="profile courses:read", secret=JWT_SECRET, algorithm="HS256",
          typ="at+jwt", **claims):
    """Build a token by hand, to test what the server must reject."""
    now = datetime.now(timezone.utc)
    payload = {"iss": "enrollment-api", "aud": "enrollment-api", "sub": str(user_id), "client_id": CLIENT_ID,
               "scope": scope, "iat": now, "exp": now + timedelta(minutes=5)}
    payload.update(claims)
    return jwt.encode(payload, secret, algorithm=algorithm, headers={"typ": typ} if typ else None)


def challenge(response):
    return response.headers["WWW-Authenticate"]


# ------------------------------------------------------------ no or bad token: 401
@pytest.mark.parametrize("header", ["", "Bearer", "Bearer   ", "Basic dXNlcjpwYXNz", "Token abc"])
def test_missing_or_malformed_header_is_401_without_an_error_code(anon, header):
    r = anon.get("/auth/me", headers={"Authorization": header} if header else {})
    assert_problem(r, 401, "unauthorized")
    assert challenge(r) == 'Bearer realm="enrollment-api"'  # RFC 6750: no error code when no token was sent


def test_garbage_token(anon):
    r = anon.get("/auth/me", headers=bearer("not.a.jwt"))
    assert_problem(r, 401, "unauthorized")
    assert 'error="invalid_token"' in challenge(r)


def test_expired_token_says_so(anon):
    r = anon.get("/auth/me", headers=bearer(forge(exp=datetime.now(timezone.utc) - timedelta(seconds=5))))
    body = assert_problem(r, 401, "unauthorized")
    assert "expired" in body["detail"] and 'error="invalid_token"' in challenge(r)


def test_token_signed_with_another_secret(anon):
    assert_problem(anon.get("/auth/me", headers=bearer(forge(secret="another-secret-" + "y" * 40))),
                   401, "unauthorized")


def test_alg_none_token(anon):
    now = datetime.now(timezone.utc)
    token = jwt.encode({"iss": "enrollment-api", "aud": "enrollment-api", "sub": "1", "client_id": CLIENT_ID,
                        "scope": "profile", "iat": now, "exp": now + timedelta(hours=1)},
                       key=None, algorithm="none", headers={"typ": "at+jwt"})
    assert_problem(anon.get("/auth/me", headers=bearer(token)), 401, "unauthorized")


def test_tampered_payload(student_session, anon):
    header, _, signature = student_session["tokens"]["access_token"].split(".")
    evil = jwt.utils.base64url_encode(
        b'{"sub":"1","scope":"users:read courses:write","client_id":"x","iss":"enrollment-api",'
        b'"aud":"enrollment-api","exp":9999999999,"iat":1}').decode()
    assert_problem(anon.get("/auth/me", headers=bearer(f"{header}.{evil}.{signature}")), 401, "unauthorized")


@pytest.mark.parametrize("override", [
    {"iss": "someone-else"}, {"aud": "another-api"}, {"typ": "JWT"}, {"typ": None}, {"user_id": "abc"},
])
def test_wrong_issuer_audience_type_or_subject(anon, override):
    assert_problem(anon.get("/auth/me", headers=bearer(forge(**override))), 401, "unauthorized")


@pytest.mark.parametrize("missing", ["exp", "iat", "sub", "iss", "aud", "client_id", "scope"])
def test_tokens_missing_a_required_claim(anon, missing):
    now = datetime.now(timezone.utc)
    claims = {"iss": "enrollment-api", "aud": "enrollment-api", "sub": "1", "client_id": CLIENT_ID,
              "scope": "profile", "iat": now, "exp": now + timedelta(minutes=5)}
    del claims[missing]
    token = jwt.encode(claims, JWT_SECRET, algorithm="HS256", headers={"typ": "at+jwt"})
    assert_problem(anon.get("/auth/me", headers=bearer(token)), 401, "unauthorized")


def test_a_refresh_token_is_not_an_access_token(student_session, anon):
    r = anon.get("/auth/me", headers=bearer(student_session["tokens"]["refresh_token"]))
    assert_problem(r, 401, "unauthorized")


def test_token_of_a_deleted_account_stops_working(student_session, client):
    client.delete(f"/students/{student_session['user']['studentId']}")  # also removes the account
    assert_problem(student_session["client"].get("/auth/me"), 401, "unauthorized")


# ------------------------------------------------------------ valid token, missing scope: 403
def test_a_token_without_the_scope_gets_403_insufficient_scope(login, anon):
    token = login("admin@example.com", "Admin#Pass123", scope="profile").json["access_token"]
    assert anon.get("/auth/me", headers=bearer(token)).status_code == 200
    r = anon.get("/courses", headers=bearer(token))
    assert_problem(r, 403, "insufficient-scope")
    assert 'error="insufficient_scope"' in challenge(r) and 'scope="courses:read"' in challenge(r)


@pytest.mark.parametrize("method, path, body, needed", [
    ("GET", "/courses", None, "courses:read"),
    ("POST", "/courses", {"code": "CSE1101", "title": "T", "seats": 5}, "courses:write"),
    ("GET", "/students", None, "students:read"),
    ("POST", "/students", {"name": "X", "email": "x@x.io"}, "students:write"),
    ("GET", "/users", None, "users:read"),
    ("GET", "/enrollments", None, "enrollments:read"),
    ("POST", "/enrollments", {"studentId": 1, "courseId": 1}, "enrollments:write"),
    ("GET", "/auth/me", None, "profile"),
])
def test_every_endpoint_names_the_scope_it_needs(login, anon, method, path, body, needed):
    all_scopes = "profile courses:read courses:write students:read students:write enrollments:read enrollments:write users:read"
    others = " ".join(s for s in all_scopes.split() if s != needed)
    token = login("admin@example.com", "Admin#Pass123", scope=others).json["access_token"]
    r = anon.open(path, method=method, json=body, headers=bearer(token))
    assert_problem(r, 403, "insufficient-scope")
    assert f'scope="{needed}"' in challenge(r)


def test_a_signed_token_cannot_exceed_the_role(student_session):
    """Even with a valid signature, the server re-checks what the user's role allows."""
    user_id = student_session["user"]["id"]
    token = forge(user_id=user_id, scope="profile courses:write students:write users:read")
    client = student_session["client"]
    r = client.post("/courses", json={"code": "CSE1101", "title": "T", "seats": 5}, headers=bearer(token))
    assert_problem(r, 403, "insufficient-scope")
    assert client.get("/users", headers=bearer(token)).status_code == 403


# ------------------------------------------------------------ app-only tokens (client_credentials)
@pytest.fixture
def service_token(token_post):
    return token_post({"grant_type": "client_credentials"}).json["access_token"]


def test_service_token_can_read_courses(anon, service_token, make_course):
    course = make_course()
    assert anon.get("/courses", headers=bearer(service_token)).json["count"] == 1
    assert anon.get(f"/courses/{course['id']}", headers=bearer(service_token)).status_code == 200


@pytest.mark.parametrize("method, path, body", [
    ("GET", "/auth/me", None), ("GET", "/students", None), ("GET", "/enrollments", None),
    ("GET", "/users", None), ("POST", "/courses", {"code": "CSE1101", "title": "T", "seats": 5}),
    ("DELETE", "/courses/1", None), ("POST", "/enrollments", {"studentId": 1, "courseId": 1}),
])
def test_service_token_cannot_do_anything_else(anon, service_token, method, path, body):
    assert_problem(anon.open(path, method=method, json=body, headers=bearer(service_token)), 403, "insufficient-scope")


def test_a_forged_service_token_with_user_scopes_still_cannot_write(anon):
    token = forge(user_id="client:enrollment-postman", scope="courses:read courses:write profile")
    r = anon.post("/courses", json={"code": "CSE1101", "title": "T", "seats": 5}, headers=bearer(token))
    assert r.status_code == 403
    assert anon.get("/auth/me", headers=bearer(token)).status_code == 403


def test_an_endpoint_that_needs_a_user_refuses_app_only_tokens_even_with_the_scope(app, anon, token_post):
    """Second line of defence: if a future endpoint needs a scope an app can hold but
    forgets allow_client, an app-only token must still be refused."""
    from app.security.http import protected

    @app.get("/_probe")
    @protected("courses:read")  # note: no allow_client
    def probe():
        return "ok"

    service_token = token_post({"grant_type": "client_credentials"}).json["access_token"]
    assert_problem(anon.get("/_probe", headers=bearer(service_token)), 403, "forbidden")
