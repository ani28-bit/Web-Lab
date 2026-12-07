import base64
import re
import secrets
from urllib.parse import parse_qs, urlencode, urlparse

import pytest

from app import create_app
from app.security.pkce import challenge_for

ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "Admin#Pass123"
JWT_SECRET = "test-secret-" + "x" * 40
CLIENT_ID = "enrollment-postman"
CLIENT_SECRET = "client-secret-for-tests-" + "z" * 10
PUBLIC_CLIENT_ID = "enrollment-public"
REDIRECT_URI = "https://oauth.pstmn.io/v1/callback"


def base_settings(**extra):
    """Settings every test app needs (fast password hashing keeps tests quick)."""
    settings = {
        "APP_ENV": "test", "LOG_LEVEL": "WARNING", "MAX_SEATS": "50",
        "STORAGE": "memory", "DATABASE_PATH": ":memory:",
        "JWT_SECRET": JWT_SECRET, "ADMIN_EMAIL": ADMIN_EMAIL, "ADMIN_PASSWORD": ADMIN_PASSWORD,
        "OAUTH_CLIENT_ID": CLIENT_ID, "OAUTH_CLIENT_SECRET": CLIENT_SECRET,
        "OAUTH_PUBLIC_CLIENT_ID": PUBLIC_CLIENT_ID,
        "PASSWORD_HASH_METHOD": "pbkdf2:sha256:1000", "MAIL_BACKEND": "memory",
    }
    settings.update(extra)
    return settings


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def basic(client_id=CLIENT_ID, secret=CLIENT_SECRET):
    raw = base64.b64encode(f"{client_id}:{secret}".encode()).decode()
    return {"Authorization": f"Basic {raw}"}


def pkce_pair():
    verifier = secrets.token_urlsafe(48)  # 64 URL-safe characters
    return verifier, challenge_for(verifier)


def location_params(response):
    return {k: v[0] for k, v in parse_qs(urlparse(response.headers["Location"]).query).items()}


@pytest.fixture(params=["memory", "sqlite"])
def app(request):
    """Every test using `app` or `client` runs twice: once per storage backend.
    Same tests, same expectations: that is the proof the storage is swappable."""
    return create_app(base_settings(STORAGE=request.param))


@pytest.fixture
def anon(app):
    """A client with no token (what a stranger sends)."""
    return app.test_client()


@pytest.fixture
def client(app):
    """A client logged in as the admin: most API tests use this one."""
    c = app.test_client()
    r = c.post("/oauth/token", headers=basic(),
               data={"grant_type": "password", "username": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert r.status_code == 200, r.json
    c.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {r.json['access_token']}"
    return c


def emailed_code(app, to):
    """The 6-digit code in the newest email sent to `to` (memory mail backend)."""
    mail = app.extensions["mailer"].latest(to)
    assert mail is not None, f"no email was sent to {to}"
    return re.search(r"\b(\d{6})\b", mail.body).group(1)


@pytest.fixture
def register(anon, app):
    """Register a student. By default also verifies the email, so the account can sign in;
    pass verify=False to keep it unverified."""
    def _register(name="Salma Akter", email="salma@example.com", password="Passw0rdOK", verify=True):
        r = anon.post("/auth/register", json={"name": name, "email": email, "password": password})
        if verify and r.status_code == 201:
            v = anon.post("/auth/verify-email", json={"email": r.json["email"],
                                                     "code": emailed_code(app, r.json["email"])})
            assert v.status_code == 200, v.json
        return r
    return _register


@pytest.fixture
def token_post(anon):
    """POST /oauth/token. Confidential client auth (Basic) unless told otherwise."""
    def _post(form, auth="default"):
        headers = basic() if auth == "default" else (auth or {})
        return anon.post("/oauth/token", data=form, headers=headers)
    return _post


@pytest.fixture
def login(token_post):
    """Password grant: login(email, password, scope=None) -> the /oauth/token response."""
    def _login(email, password, scope=None, auth="default"):
        form = {"grant_type": "password", "username": email, "password": password}
        if scope:
            form["scope"] = scope
        return token_post(form, auth)
    return _login


@pytest.fixture
def authorize(anon):
    """Run the browser part of the code flow: GET the form, then POST it.
    Returns a dict with the verifier, the final response, and (if approved) code and state."""
    def _authorize(email=ADMIN_EMAIL, password=ADMIN_PASSWORD, *, client_id=PUBLIC_CLIENT_ID,
                   scope=None, state="state-123", action="approve", redirect_uri=REDIRECT_URI):
        verifier, challenge = pkce_pair()
        query = {"response_type": "code", "client_id": client_id, "redirect_uri": redirect_uri,
                 "code_challenge": challenge, "code_challenge_method": "S256"}
        if scope:
            query["scope"] = scope
        if state is not None:
            query["state"] = state
        page = anon.get("/oauth/authorize?" + urlencode(query))
        assert page.status_code == 200, page.get_data(as_text=True)
        token = re.search(r'name="request_token" value="([^"]+)"', page.get_data(as_text=True)).group(1)
        resp = anon.post("/oauth/authorize", data={"request_token": token, "email": email,
                                                  "password": password, "action": action})
        out = {"verifier": verifier, "response": resp, "challenge": challenge, "code": None, "state": None}
        if resp.status_code == 302:
            params = location_params(resp)
            out["code"], out["state"] = params.get("code"), params.get("state")
        return out
    return _authorize


@pytest.fixture
def student_session(app, register, login):
    """A registered student: {'client', 'user', 'tokens'}; client sends the student's access token."""
    user = register().json
    tokens = login("salma@example.com", "Passw0rdOK").json
    c = app.test_client()
    c.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {tokens['access_token']}"
    return {"client": c, "user": user, "tokens": tokens}


@pytest.fixture
def make_student(client):
    def _make(name="Rahim Uddin", email="rahim@example.com"):
        r = client.post("/students", json={"name": name, "email": email})
        assert r.status_code == 201, r.json
        return r.json
    return _make


@pytest.fixture
def make_course(client):
    def _make(code="CSE3102L", title="Web Technology Lab", seats=2):
        r = client.post("/courses", json={"code": code, "title": title, "seats": seats})
        assert r.status_code == 201, r.json
        return r.json
    return _make


@pytest.fixture
def enroll(client):
    def _enroll(student_id, course_id):
        return client.post("/enrollments", json={"studentId": student_id, "courseId": course_id})
    return _enroll


def assert_problem(response, status, code):
    """Every failure must use the same RFC 9457 shape."""
    assert response.status_code == status
    assert response.mimetype == "application/problem+json"
    body = response.json
    assert body["status"] == status
    assert body["type"] == f"/problems/{code}"
    assert body["requestId"] == response.headers["X-Request-ID"]
    assert body["title"] and body["detail"]
    return body


def assert_oauth_error(response, status, error):
    """RFC 6749 error from the token endpoint: {"error": ..., "error_description": ...}."""
    assert response.status_code == status
    assert response.mimetype == "application/json"
    body = response.json
    assert body["error"] == error
    assert body["error_description"]
    assert body["requestId"] == response.headers["X-Request-ID"]
    assert response.headers["Cache-Control"] == "no-store"
    return body
