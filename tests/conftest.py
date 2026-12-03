import pytest

from app import create_app

ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "Admin#Pass123"
JWT_SECRET = "test-secret-" + "x" * 40


def base_settings(**extra):
    """Settings every test app needs (fast password hashing keeps tests quick)."""
    settings = {
        "APP_ENV": "test", "LOG_LEVEL": "WARNING", "MAX_SEATS": "50",
        "STORAGE": "memory", "DATABASE_PATH": ":memory:",
        "JWT_SECRET": JWT_SECRET, "ADMIN_EMAIL": ADMIN_EMAIL, "ADMIN_PASSWORD": ADMIN_PASSWORD,
        "PASSWORD_HASH_METHOD": "pbkdf2:sha256:1000",
    }
    settings.update(extra)
    return settings


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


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
    r = c.post("/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert r.status_code == 200, r.json
    c.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {r.json['accessToken']}"
    return c


@pytest.fixture
def register(anon):
    def _register(name="Salma Akter", email="salma@example.com", password="Passw0rdOK"):
        return anon.post("/auth/register", json={"name": name, "email": email, "password": password})
    return _register


@pytest.fixture
def login(anon):
    def _login(email, password):
        return anon.post("/auth/login", json={"email": email, "password": password})
    return _login


@pytest.fixture
def student_session(app, register, login):
    """A registered student: {'client', 'user', 'tokens'}; client sends the student's token."""
    user = register().json
    tokens = login("salma@example.com", "Passw0rdOK").json
    c = app.test_client()
    c.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {tokens['accessToken']}"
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
