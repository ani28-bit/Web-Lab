"""Repository contract tests: the in-memory and SQLite repositories must behave
identically. Plus the things only a real database can show (persistence)."""
import pytest

from app import create_app
from app.config import Config
from tests.conftest import ADMIN_EMAIL, ADMIN_PASSWORD, base_settings, basic
from app.domain.course import Course
from app.domain.enrollment import Enrollment
from app.domain.student import Student
from app.repositories import build_repositories


@pytest.fixture(params=["memory", "sqlite"])
def repos(request):
    config = Config(base_settings(STORAGE=request.param))
    r = build_repositories(config)
    return r.students, r.courses, r.enrollments


def test_add_assigns_incrementing_ids_and_get_returns_equal_entity(repos):
    students, _, _ = repos
    a = students.add(Student(name="A", email="a@b.co"))
    b = students.add(Student(name="B", email="b@b.co"))
    assert (a.id, b.id) == (1, 2)
    assert students.get(1) == Student(id=1, name="A", email="a@b.co")
    assert students.get(99) is None


def test_changes_persist_only_after_save(repos):
    _, courses, _ = repos
    c = courses.add(Course(code="CSE1101", title="T", seats=5))
    fetched = courses.get(c.id)
    fetched.title = "Changed"
    assert courses.get(c.id).title == "T"
    courses.save(fetched)
    assert courses.get(c.id).title == "Changed"


def test_delete_and_ids_are_not_reused(repos):
    students, _, _ = repos
    first = students.add(Student(name="A", email="a@b.co"))
    students.delete(first.id)
    assert students.get(first.id) is None
    assert students.add(Student(name="B", email="b@b.co")).id == 2


def test_lookups_and_listing(repos):
    students, courses, _ = repos
    students.add(Student(name="A", email="a@b.co"))
    courses.add(Course(code="CSE1101", title="Full", seats=1, enrolled=1))
    courses.add(Course(code="CSE1102", title="Open", seats=2))
    assert students.find_by_email("a@b.co").name == "A"
    assert students.find_by_email("x@b.co") is None
    assert courses.find_by_code("CSE1102").title == "Open"
    assert [c.code for c in courses.list()] == ["CSE1101", "CSE1102"]
    assert [c.code for c in courses.list(only_available=True)] == ["CSE1102"]


def test_enrollment_queries(repos):
    students, courses, enrollments = repos
    for n in (1, 2):
        students.add(Student(name=f"S{n}", email=f"s{n}@b.co"))
        courses.add(Course(code=f"CSE110{n}", title="T", seats=5))
    enrollments.add(Enrollment(student_id=1, course_id=1))
    enrollments.add(Enrollment(student_id=1, course_id=2))
    enrollments.add(Enrollment(student_id=2, course_id=1))
    assert len(enrollments.list()) == 3
    assert len(enrollments.list(student_id=1)) == 2
    assert len(enrollments.list(course_id=1)) == 2
    assert len(enrollments.list(student_id=2, course_id=1)) == 1
    assert enrollments.exists(1, 2) and not enrollments.exists(2, 2)
    assert enrollments.count_for_student(1) == 2
    assert enrollments.count_for_course(1) == 2


def test_sql_injection_text_is_stored_as_plain_data():
    app = create_app(base_settings(STORAGE="sqlite"))
    client = _admin(app)
    evil = "x'); DROP TABLE students;--"
    r = client.post("/students", json={"name": evil, "email": "evil@b.co"})
    assert r.status_code == 201
    assert client.get("/students/1").json["name"] == evil
    assert client.get("/students").json["count"] == 1  # table still exists


def _admin(app):
    c = app.test_client()
    token = c.post("/oauth/token", headers=basic(), data={
        "grant_type": "password", "username": ADMIN_EMAIL, "password": ADMIN_PASSWORD}).json["access_token"]
    c.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {token}"
    return c


def test_sqlite_data_survives_an_app_restart(tmp_path):
    settings = base_settings(STORAGE="sqlite", DATABASE_PATH=str(tmp_path / "test.db"))
    first = _admin(create_app(settings))
    first.post("/students", json={"name": "Rahim", "email": "r@b.co"})
    first.post("/courses", json={"code": "CSE3102L", "title": "Web Lab", "seats": 1})
    first.post("/enrollments", json={"studentId": 1, "courseId": 1})

    second = _admin(create_app(settings))  # "restart": new app, same file (admin login still works)
    assert second.get("/students/1").json["name"] == "Rahim"
    assert second.get("/courses/1").json["availableSeats"] == 0
    assert second.get("/enrollments").json["count"] == 1
    assert second.post("/enrollments", json={"studentId": 1, "courseId": 1}).status_code == 409


def test_memory_data_does_not_survive_an_app_restart():
    settings = base_settings(STORAGE="memory")
    _admin(create_app(settings)).post("/students", json={"name": "A", "email": "a@b.co"})
    assert _admin(create_app(settings)).get("/students").json["count"] == 0


def test_database_enforces_uniqueness_even_if_a_service_forgot(tmp_path):
    import sqlite3
    config = Config(base_settings(STORAGE="sqlite", DATABASE_PATH=str(tmp_path / "t.db")))
    students = build_repositories(config).students
    students.add(Student(name="A", email="a@b.co"))
    with pytest.raises(sqlite3.IntegrityError):
        students.add(Student(name="B", email="a@b.co"))


def test_database_rejects_enrollment_for_missing_student(tmp_path):
    import sqlite3
    config = Config(base_settings(STORAGE="sqlite", DATABASE_PATH=str(tmp_path / "t.db")))
    enrollments = build_repositories(config).enrollments
    with pytest.raises(sqlite3.IntegrityError):  # foreign key
        enrollments.add(Enrollment(student_id=1, course_id=1))


# ---- OAuth storage: same contract on both backends -----------------------------
@pytest.fixture(params=["memory", "sqlite"])
def oauth_repos(request):
    return build_repositories(Config(base_settings(STORAGE=request.param)))


def test_client_repository_upserts_and_returns_copies(oauth_repos):
    from app.domain.oauth import OAuthClient
    clients = oauth_repos.clients
    clients.upsert(OAuthClient("web", "Web", "hash1", ["https://a/cb"], ["authorization_code"], ["profile"]))
    clients.upsert(OAuthClient("web", "Web v2", None, ["https://a/cb", "https://b/cb"], ["refresh_token"], ["profile"]))
    got = clients.get("web")
    assert (got.name, got.secret_hash, got.is_confidential) == ("Web v2", None, False)
    assert got.redirect_uris == ["https://a/cb", "https://b/cb"] and got.allows("refresh_token")
    got.name = "changed locally"
    assert clients.get("web").name == "Web v2"
    assert clients.get("nobody") is None


def test_authorization_code_repository(oauth_repos):
    from app.domain.oauth import AuthorizationCode
    codes = oauth_repos.codes
    codes.add(AuthorizationCode("h1", "web", 7, "https://a/cb", ["profile", "courses:read"], "c" * 43, 123.5))
    got = codes.get("h1")
    assert (got.user_id, got.scopes, got.expires_at, got.used) == (7, ["profile", "courses:read"], 123.5, False)
    codes.mark_used("h1")
    assert codes.get("h1").used is True
    assert codes.get("missing") is None


def test_refresh_token_repository(oauth_repos):
    from app.domain.oauth import RefreshToken
    tokens = oauth_repos.refresh_tokens
    for h, fam in (("t1", "famA"), ("t2", "famA"), ("t3", "famB")):
        tokens.add(RefreshToken(h, fam, "web", 7, ["profile"], 999.0))
    tokens.revoke("t1")
    assert tokens.get("t1").revoked and not tokens.get("t2").revoked
    tokens.revoke_family("famA")
    assert tokens.get("t2").revoked and not tokens.get("t3").revoked
    assert len(tokens.list_for_user(7)) == 3 and tokens.list_for_user(8) == []
    assert tokens.get("nope") is None


def _register_verified(app, client):
    from tests.conftest import emailed_code
    client.post("/auth/register", json={"name": "S", "email": "s@b.co", "password": "Passw0rdOK"})
    client.post("/auth/verify-email", json={"email": "s@b.co", "code": emailed_code(app, "s@b.co")})


def test_refresh_token_survives_a_restart_on_sqlite(tmp_path):
    settings = base_settings(STORAGE="sqlite", DATABASE_PATH=str(tmp_path / "oauth.db"))
    app1 = create_app(settings)
    c1 = app1.test_client()
    _register_verified(app1, c1)
    tokens = c1.post("/oauth/token", headers=basic(), data={
        "grant_type": "password", "username": "s@b.co", "password": "Passw0rdOK"}).json

    c2 = create_app(settings).test_client()  # restart: new app, same file, clients re-registered
    r = c2.post("/oauth/token", headers=basic(), data={
        "grant_type": "refresh_token", "refresh_token": tokens["refresh_token"]})
    assert r.status_code == 200
    # and the old access token still verifies (same signing secret)
    assert c2.get("/auth/me", headers={"Authorization": f"Bearer {tokens['access_token']}"}).status_code == 200


def test_refresh_token_does_not_survive_a_restart_in_memory():
    settings = base_settings(STORAGE="memory")
    app1 = create_app(settings)
    c1 = app1.test_client()
    _register_verified(app1, c1)
    tokens = c1.post("/oauth/token", headers=basic(), data={
        "grant_type": "password", "username": "s@b.co", "password": "Passw0rdOK"}).json
    c2 = create_app(settings).test_client()
    r = c2.post("/oauth/token", headers=basic(), data={
        "grant_type": "refresh_token", "refresh_token": tokens["refresh_token"]})
    assert r.status_code == 400
