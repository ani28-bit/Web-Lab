"""Who may call what: 401 (no token), 403 (wrong role or someone else's data)."""
import pytest

from tests.conftest import assert_problem, bearer


# (method, path, json body or None)
ADMIN_ONLY = [
    ("GET", "/users", None),
    ("GET", "/users/1", None),
    ("GET", "/students", None),
    ("POST", "/students", {"name": "X", "email": "x@x.io"}),
    ("PUT", "/students/1", {"name": "X", "email": "x@x.io"}),
    ("DELETE", "/students/1", None),
    ("POST", "/courses", {"code": "CSE1101", "title": "T", "seats": 5}),
    ("PUT", "/courses/1", {"code": "CSE1101", "title": "T", "seats": 5}),
    ("DELETE", "/courses/1", None),
]
ANY_LOGGED_IN = [
    ("GET", "/courses", None),
    ("GET", "/courses/1", None),
    ("GET", "/enrollments", None),
    ("POST", "/enrollments", {"studentId": 1, "courseId": 1}),
    ("GET", "/enrollments/1", None),
    ("DELETE", "/enrollments/1", None),
    ("GET", "/auth/me", None),
]


def send(client, method, path, body):
    return client.open(path, method=method, json=body)


@pytest.mark.parametrize("method, path, body", ADMIN_ONLY + ANY_LOGGED_IN)
def test_anonymous_requests_are_rejected_with_401(anon, method, path, body):
    assert_problem(send(anon, method, path, body), 401, "unauthorized")


@pytest.mark.parametrize("method, path, body", ADMIN_ONLY)
def test_students_are_forbidden_from_admin_endpoints(student_session, method, path, body):
    r = send(student_session["client"], method, path, body)
    assert r.status_code == 403 and r.mimetype == "application/problem+json"
    # 'insufficient-scope' (the token has no such scope) or 'forbidden' (scope ok, role not)
    assert r.json["type"] in ("/problems/insufficient-scope", "/problems/forbidden")


def test_public_endpoints_need_no_token(anon):
    assert anon.get("/health").status_code == 200
    assert anon.post("/oauth/token", data={"grant_type": "password"}).status_code == 401  # reachable
    assert anon.post("/auth/register", json={}).status_code == 422  # reachable
    assert anon.get("/.well-known/oauth-authorization-server").status_code == 200


def test_student_can_browse_courses(student_session, make_course):
    course = make_course()
    c = student_session["client"]
    assert c.get("/courses").json["count"] == 1
    assert c.get(f"/courses/{course['id']}").status_code == 200


def test_admin_can_use_admin_endpoints(client, make_course):
    assert client.get("/users").json["count"] == 1  # just the seeded admin
    assert make_course()["id"] == 1


# ---------------------------------------------------------- object-level rules
def test_student_reads_own_profile_but_not_others(student_session, make_student):
    own = student_session["user"]["studentId"]
    other = make_student(email="other@example.com")
    c = student_session["client"]
    assert c.get(f"/students/{own}").status_code == 200
    assert_problem(c.get(f"/students/{other['id']}"), 403, "forbidden")


def test_student_enrolls_themselves_only(student_session, make_student, make_course):
    course = make_course(seats=5)
    other = make_student(email="other@example.com")
    c, me = student_session["client"], student_session["user"]["studentId"]

    ok = c.post("/enrollments", json={"studentId": me, "courseId": course["id"]})
    assert ok.status_code == 201
    assert_problem(c.post("/enrollments", json={"studentId": other["id"], "courseId": course["id"]}), 403, "forbidden")


def test_admin_can_enroll_any_student(client, make_student, make_course):
    s, c = make_student(), make_course()
    assert client.post("/enrollments", json={"studentId": s["id"], "courseId": c["id"]}).status_code == 201


def test_forbidden_is_checked_before_business_rules(student_session, make_student, make_course):
    """A student must not learn anything about other people's enrollments (e.g. 'course is full')."""
    course = make_course(seats=1)
    other = make_student(email="other@example.com")
    r = student_session["client"].post("/enrollments", json={"studentId": other["id"], "courseId": course["id"]})
    assert_problem(r, 403, "forbidden")


def test_student_sees_only_their_own_enrollments(student_session, client, make_student, make_course):
    course = make_course(seats=5)
    other = make_student(email="other@example.com")
    client.post("/enrollments", json={"studentId": other["id"], "courseId": course["id"]})
    me = student_session["user"]["studentId"]
    c = student_session["client"]
    c.post("/enrollments", json={"studentId": me, "courseId": course["id"]})

    mine = c.get("/enrollments").json
    assert mine["count"] == 1 and mine["items"][0]["studentId"] == me
    assert client.get("/enrollments").json["count"] == 2  # admin sees everything
    # filters cannot be used to peek at others
    assert c.get(f"/enrollments?studentId={me}").json["count"] == 1
    assert_problem(c.get(f"/enrollments?studentId={other['id']}"), 403, "forbidden")


def test_student_cannot_read_or_drop_someone_elses_enrollment(student_session, client, make_student, make_course):
    course = make_course(seats=5)
    other = make_student(email="other@example.com")
    theirs = client.post("/enrollments", json={"studentId": other["id"], "courseId": course["id"]}).json
    c = student_session["client"]
    assert_problem(c.get(f"/enrollments/{theirs['id']}"), 403, "forbidden")
    assert_problem(c.delete(f"/enrollments/{theirs['id']}"), 403, "forbidden")
    assert client.get(f"/enrollments/{theirs['id']}").status_code == 200  # untouched


def test_student_can_manage_their_own_enrollment(student_session, make_course):
    course = make_course(seats=1)
    c, me = student_session["client"], student_session["user"]["studentId"]
    e = c.post("/enrollments", json={"studentId": me, "courseId": course["id"]}).json
    assert c.get(f"/enrollments/{e['id']}").status_code == 200
    assert c.delete(f"/enrollments/{e['id']}").status_code == 204
    assert c.get(f"/courses/{course['id']}").json["availableSeats"] == 1


def test_deleting_a_student_profile_removes_their_login(client, register, login):
    user = register().json
    assert login("salma@example.com", "Passw0rdOK").status_code == 200
    assert client.delete(f"/students/{user['studentId']}").status_code == 204
    gone = login("salma@example.com", "Passw0rdOK")
    assert gone.status_code == 400 and gone.json["error"] == "invalid_grant"
    assert client.get("/users").json["count"] == 1  # only the admin remains


def test_forbidden_beats_validation_and_business_rules_for_a_student_token(student_session):
    """The student asks for something outside their role: 403 comes first."""
    r = student_session["client"].post("/courses", json={})  # an invalid body, but forbidden anyway
    assert r.status_code == 403


def test_users_endpoint_never_exposes_password_hashes(client, register):
    register()
    text = client.get("/users").get_data(as_text=True)
    assert "password" not in text.lower() and "pbkdf2" not in text
