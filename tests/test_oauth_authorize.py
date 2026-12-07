"""Authorization code flow with PKCE: /oauth/authorize (browser) then /oauth/token."""
import logging
import re
import time
from urllib.parse import urlencode

import pytest

from tests.conftest import (ADMIN_EMAIL, ADMIN_PASSWORD, CLIENT_ID, CLIENT_SECRET, PUBLIC_CLIENT_ID,
                            REDIRECT_URI, assert_oauth_error, basic, bearer, location_params, pkce_pair)

STUDENT = ("salma@example.com", "Passw0rdOK")


def exchange(token_post, code, verifier, *, client_id=PUBLIC_CLIENT_ID, redirect_uri=REDIRECT_URI,
             secret=None, **extra):
    form = {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri,
            "code_verifier": verifier, "client_id": client_id, **extra}
    if secret:
        form["client_secret"] = secret
    return token_post(form, auth=None)


def authorize_url(**overrides):
    _, challenge = pkce_pair()
    query = {"response_type": "code", "client_id": PUBLIC_CLIENT_ID, "redirect_uri": REDIRECT_URI,
             "code_challenge": challenge, "code_challenge_method": "S256", "state": "abc"}
    query.update(overrides)
    return "/oauth/authorize?" + urlencode({k: v for k, v in query.items() if v is not None})


# ------------------------------------------------------------ the happy path
def test_full_flow_with_a_public_client(register, authorize, token_post, anon):
    register()
    result = authorize(*STUDENT, scope="profile courses:read")
    assert result["response"].status_code == 302
    assert result["response"].headers["Location"].startswith(REDIRECT_URI + "?")
    assert result["state"] == "state-123"          # returned unchanged
    assert result["code"]

    r = exchange(token_post, result["code"], result["verifier"])
    assert r.status_code == 200
    assert r.json["token_type"] == "Bearer" and r.json["scope"] == "profile courses:read"
    assert r.json["refresh_token"]
    me = anon.get("/auth/me", headers=bearer(r.json["access_token"]))
    assert me.status_code == 200 and me.json["email"] == "salma@example.com"
    assert anon.get("/courses", headers=bearer(r.json["access_token"])).status_code == 200
    # the token only has the scopes that were approved:
    assert anon.get("/enrollments", headers=bearer(r.json["access_token"])).status_code == 403


def test_full_flow_with_the_confidential_client_needs_its_secret(authorize, token_post):
    result = authorize(client_id=CLIENT_ID)
    no_secret = exchange(token_post, result["code"], result["verifier"], client_id=CLIENT_ID)
    assert_oauth_error(no_secret, 401, "invalid_client")
    # a failed client login does not burn the code for the real client
    result = authorize(client_id=CLIENT_ID)
    ok = exchange(token_post, result["code"], result["verifier"], client_id=CLIENT_ID, secret=CLIENT_SECRET)
    assert ok.status_code == 200


def test_state_is_optional(authorize):
    result = authorize(state=None)
    assert result["code"] and result["state"] is None


def test_student_never_receives_admin_scopes_even_through_the_code_flow(register, authorize, token_post):
    register()
    result = authorize(*STUDENT, scope="profile courses:write users:read")
    r = exchange(token_post, result["code"], result["verifier"])
    assert r.json["scope"] == "profile"


def test_authorize_page_contents_and_headers(anon):
    page = anon.get(authorize_url(scope="profile courses:read"))
    html = page.get_data(as_text=True)
    assert page.status_code == 200 and page.mimetype == "text/html"
    assert "Enrollment web app" in html and "Browse courses" in html
    assert 'name="request_token"' in html and 'type="password"' in html
    assert page.headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in page.headers["Content-Security-Policy"]
    assert page.headers["Cache-Control"] == "no-store"


def test_state_is_never_echoed_into_the_page(anon):
    page = anon.get(authorize_url(state="<script>alert(1)</script>"))
    assert "<script>alert(1)</script>" not in page.get_data(as_text=True)


# ------------------------------------------------------------ code rules
def test_a_code_works_only_once(authorize, token_post):
    result = authorize()
    assert exchange(token_post, result["code"], result["verifier"]).status_code == 200
    again = exchange(token_post, result["code"], result["verifier"])
    body = assert_oauth_error(again, 400, "invalid_grant")
    assert "already used" in body["error_description"]


def test_wrong_pkce_verifier_is_rejected_and_burns_the_code(authorize, token_post):
    result = authorize()
    wrong_verifier, _ = pkce_pair()
    assert_oauth_error(exchange(token_post, result["code"], wrong_verifier), 400, "invalid_grant")
    # the code is single use, so even the right verifier is too late now
    assert_oauth_error(exchange(token_post, result["code"], result["verifier"]), 400, "invalid_grant")


@pytest.mark.parametrize("verifier", ["", "short", "has spaces " * 6, "x" * 129, "ünïcödé" * 8])
def test_missing_or_malformed_verifier(authorize, token_post, verifier):
    result = authorize()
    r = exchange(token_post, result["code"], verifier)
    assert_oauth_error(r, 400, "invalid_request")


def test_redirect_uri_must_match_the_authorization_request(authorize, token_post):
    result = authorize()
    r = exchange(token_post, result["code"], result["verifier"], redirect_uri="http://localhost:3000/callback")
    assert_oauth_error(r, 400, "invalid_grant")


def test_code_cannot_be_used_by_another_client(authorize, token_post):
    result = authorize(client_id=PUBLIC_CLIENT_ID)
    r = exchange(token_post, result["code"], result["verifier"], client_id=CLIENT_ID, secret=CLIENT_SECRET)
    assert_oauth_error(r, 400, "invalid_grant")


def test_expired_code(app, authorize, token_post):
    result = authorize()
    app.extensions["oauth_service"].clock = lambda: time.time() + 120  # code lives 60 s
    assert_oauth_error(exchange(token_post, result["code"], result["verifier"]), 400, "invalid_grant")


@pytest.mark.parametrize("code", ["", "garbage", "a" * 100])
def test_unknown_code(token_post, code):
    verifier, _ = pkce_pair()
    r = exchange(token_post, code, verifier)
    assert r.status_code == 400 and r.json["error"] in ("invalid_grant", "invalid_request")


def test_codes_are_stored_hashed(app, authorize):
    result = authorize()
    repo = app.extensions["oauth_service"].codes
    assert repo.get(result["code"]) is None  # the raw code is not a key anywhere


def test_the_authorization_grant_is_not_allowed_for_unknown_grant_clients(token_post):
    r = token_post({"grant_type": "authorization_code", "code": "x", "code_verifier": "v" * 50,
                    "client_id": "nobody"}, auth=None)
    assert_oauth_error(r, 401, "invalid_client")


# ------------------------------------------------------------ bad authorization requests
def test_unknown_client_shows_an_error_page_and_never_redirects(anon):
    r = anon.get(authorize_url(client_id="nobody"))
    assert r.status_code == 400 and "Location" not in r.headers
    assert "Unknown client" in r.get_data(as_text=True)


@pytest.mark.parametrize("uri", ["https://evil.example/callback", REDIRECT_URI + "/extra",
                                 REDIRECT_URI + "?x=1", "http://oauth.pstmn.io/v1/callback", "", None])
def test_unregistered_redirect_uri_never_redirects(anon, uri):
    """Open redirects are how codes get stolen: the match must be exact."""
    r = anon.get(authorize_url(redirect_uri=uri))
    assert r.status_code == 400 and "Location" not in r.headers


@pytest.mark.parametrize("overrides, error", [
    ({"code_challenge": None}, "invalid_request"),
    ({"code_challenge": "too-short"}, "invalid_request"),
    ({"code_challenge_method": "plain"}, "invalid_request"),
    ({"code_challenge_method": None}, "invalid_request"),
    ({"response_type": "token"}, "unsupported_response_type"),
    ({"response_type": None}, "unsupported_response_type"),
    ({"scope": "profile root"}, "invalid_scope"),
])
def test_request_errors_go_back_to_the_client_with_state(anon, overrides, error):
    r = anon.get(authorize_url(**overrides))
    assert r.status_code == 302
    params = location_params(r)
    assert params["error"] == error and params["state"] == "abc"
    assert r.headers["Location"].startswith(REDIRECT_URI)


# ------------------------------------------------------------ the sign-in form
def test_denying_redirects_with_access_denied(authorize):
    result = authorize(action="deny")
    params = location_params(result["response"])
    assert result["response"].status_code == 302 and result["code"] is None
    assert params["error"] == "access_denied" and params["state"] == "state-123"


def test_wrong_password_redisplays_the_form_and_issues_no_code(register, authorize):
    register()
    result = authorize(STUDENT[0], "WrongPass1")
    assert result["response"].status_code == 401 and result["code"] is None
    assert "Invalid email or password" in result["response"].get_data(as_text=True)


def test_unknown_user_gets_the_same_message(authorize):
    result = authorize("nobody@example.com", "WrongPass1")
    assert result["response"].status_code == 401
    assert "Invalid email or password" in result["response"].get_data(as_text=True)


def test_form_post_without_a_valid_request_token_is_rejected(anon):
    for token in ("", "garbage", "abc.def.ghi"):
        r = anon.post("/oauth/authorize", data={"request_token": token, "email": ADMIN_EMAIL,
                                                "password": ADMIN_PASSWORD, "action": "approve"})
        assert r.status_code == 400 and "Location" not in r.headers


def test_request_token_cannot_be_edited(anon):
    page = anon.get(authorize_url()).get_data(as_text=True)
    token = re.search(r'name="request_token" value="([^"]+)"', page).group(1)
    tampered = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
    r = anon.post("/oauth/authorize", data={"request_token": tampered, "email": ADMIN_EMAIL,
                                            "password": ADMIN_PASSWORD, "action": "approve"})
    assert r.status_code == 400


def test_form_fields_cannot_override_the_signed_request(anon):
    """redirect_uri / scope sent with the POST are ignored: only the signed token counts."""
    page = anon.get(authorize_url(scope="profile")).get_data(as_text=True)
    token = re.search(r'name="request_token" value="([^"]+)"', page).group(1)
    r = anon.post("/oauth/authorize", data={
        "request_token": token, "email": ADMIN_EMAIL, "password": ADMIN_PASSWORD, "action": "approve",
        "redirect_uri": "https://evil.example/steal", "scope": "users:read courses:write"})
    assert r.status_code == 302 and r.headers["Location"].startswith(REDIRECT_URI)


def test_expired_form(anon, monkeypatch):
    page = anon.get(authorize_url()).get_data(as_text=True)
    token = re.search(r'name="request_token" value="([^"]+)"', page).group(1)
    import itsdangerous.timed as timed
    real = time.time
    monkeypatch.setattr(timed.time, "time", lambda: real() + 700)  # form lives 600 s
    r = anon.post("/oauth/authorize", data={"request_token": token, "email": ADMIN_EMAIL,
                                            "password": ADMIN_PASSWORD, "action": "approve"})
    assert r.status_code == 400 and "expired" in r.get_data(as_text=True)


def test_codes_and_passwords_are_not_logged(register, authorize, token_post, caplog):
    caplog.set_level(logging.DEBUG, logger="app")
    register(email="private.person@example.com", password="Sup3rSecretPw")
    result = authorize("private.person@example.com", "Sup3rSecretPw")
    authorize("private.person@example.com", "WrongPassw0rd")
    exchange(token_post, result["code"], result["verifier"])
    text = "\n".join(caplog.messages)
    for secret in ("Sup3rSecretPw", "WrongPassw0rd", result["code"], result["verifier"], "private.person@example.com"):
        assert secret not in text
    assert "authorization code issued" in text


# ------------------------------------------------------------ discovery
def test_metadata_describes_the_server(anon):
    body = anon.get("/.well-known/oauth-authorization-server").json
    assert body["token_endpoint"].endswith("/oauth/token")
    assert body["authorization_endpoint"].endswith("/oauth/authorize")
    assert body["code_challenge_methods_supported"] == ["S256"]
    assert "authorization_code" in body["grant_types_supported"]
    assert "courses:read" in body["scopes_supported"]
