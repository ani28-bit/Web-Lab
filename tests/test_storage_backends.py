"""Repository contract tests: the in-memory and SQLite repositories must behave
identically. Plus the things only a real database can show (persistence)."""
import pytest

from app import create_app
from app.config import Config
from tests.conftest import ADMIN_EMAIL, ADMIN_PASSWORD, base_settings
from app.domain.course import Course
from app.domain.enrollment import Enrollment
from app.domain.student import Student
from app.repositories import build_repositories


@pytest.fixture(params=["memory", "sqlite"])
def repos(request):
    config = Config(base_settings(STORAGE=request.param))
    students, courses, enrollments, _users = build_repositories(config)
    return students, courses, enrollments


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
    token = c.post("/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}).json["accessToken"]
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
    students, _, _, _ = build_repositories(config)
    students.add(Student(name="A", email="a@b.co"))
    with pytest.raises(sqlite3.IntegrityError):
        students.add(Student(name="B", email="a@b.co"))


def test_database_rejects_enrollment_for_missing_student(tmp_path):
    import sqlite3
    config = Config(base_settings(STORAGE="sqlite", DATABASE_PATH=str(tmp_path / "t.db")))
    _, _, enrollments, _ = build_repositories(config)
    with pytest.raises(sqlite3.IntegrityError):  # foreign key
        enrollments.add(Enrollment(student_id=1, course_id=1))
