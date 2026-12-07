"""Use cases and rules run with no web server and no HTTP client.
This is the 'separated layers' check from the lab."""
import logging

import pytest

from app.domain.course import Course
from app.errors import Conflict, NotFound, ValidationFailed
from app.repositories.course_repository import CourseRepository
from app.repositories.enrollment_repository import EnrollmentRepository
from app.repositories.student_repository import StudentRepository
from app.repositories.user_repository import UserRepository
from app.services.course_service import CourseService
from app.services.enrollment_service import EnrollmentService
from app.services.student_service import StudentService


@pytest.fixture
def world():
    students, courses, enrollments = StudentRepository(), CourseRepository(), EnrollmentRepository()
    return {
        "students": StudentService(students, enrollments, UserRepository()),
        "courses": CourseService(courses, enrollments, max_seats=10),
        "enrollments": EnrollmentService(students, courses, enrollments),
        "repos": (students, courses, enrollments),
    }


# ---- domain rules -------------------------------------------------------
def test_course_reserve_and_release():
    c = Course(code="CSE1101", title="T", seats=1)
    c.reserve_seat()
    assert (c.enrolled, c.available_seats) == (1, 0)
    with pytest.raises(Conflict):
        c.reserve_seat()
    c.release_seat()
    assert c.available_seats == 1


def test_release_never_goes_negative():
    c = Course(code="CSE1101", title="T", seats=1)
    c.release_seat()
    assert c.enrolled == 0


def test_change_seats_rule():
    c = Course(code="CSE1101", title="T", seats=5, enrolled=3)
    with pytest.raises(Conflict):
        c.change_seats(2)
    c.change_seats(3)
    assert c.seats == 3


# ---- services -----------------------------------------------------------
def test_enroll_use_case_end_to_end(world):
    s = world["students"].create_student("A", "a@b.co")
    c = world["courses"].create_course("CSE1101", "T", 1)
    world["enrollments"].enroll(s.id, c.id)

    assert world["courses"].get_course(c.id).available_seats == 0
    other = world["students"].create_student("B", "b@b.co")
    with pytest.raises(Conflict, match="No seats left"):
        world["enrollments"].enroll(other.id, c.id)


def test_enroll_checks_existence_first(world):
    with pytest.raises(NotFound):
        world["enrollments"].enroll(1, 1)


def test_failed_enrollment_does_not_change_state(world):
    s = world["students"].create_student("A", "a@b.co")
    c = world["courses"].create_course("CSE1101", "T", 1)
    world["enrollments"].enroll(s.id, c.id)
    with pytest.raises(Conflict):
        world["enrollments"].enroll(s.id, c.id)  # duplicate
    assert world["courses"].get_course(c.id).enrolled == 1
    assert len(world["enrollments"].list_enrollments()) == 1


def test_max_seats_is_injected_configuration(world):
    with pytest.raises(ValidationFailed) as err:
        world["courses"].create_course("CSE1101", "T", 11)
    assert err.value.errors == [{"field": "seats", "message": "must be at most 10"}]


def test_drop_releases_seat(world):
    s = world["students"].create_student("A", "a@b.co")
    c = world["courses"].create_course("CSE1101", "T", 1)
    e = world["enrollments"].enroll(s.id, c.id)
    world["enrollments"].drop(e.id)
    assert world["courses"].get_course(c.id).available_seats == 1
    with pytest.raises(NotFound):
        world["enrollments"].get_enrollment(e.id)


def test_services_log_events(world, caplog):
    caplog.set_level(logging.INFO, logger="app")
    s = world["students"].create_student("A", "a@b.co")
    c = world["courses"].create_course("CSE1101", "T", 2)
    world["enrollments"].enroll(s.id, c.id)
    assert any("student enrolled" in m and "remaining=1" in m for m in caplog.messages)


# ---- repositories (the only storage code) -------------------------------
def test_repository_returns_copies_so_changes_need_save():
    repo = CourseRepository()
    course = repo.add(Course(code="CSE1101", title="T", seats=5))
    fetched = repo.get(course.id)
    fetched.title = "Changed but not saved"
    assert repo.get(course.id).title == "T"
    repo.save(fetched)
    assert repo.get(course.id).title == "Changed but not saved"


def test_services_work_with_a_fake_repository():
    """Dependency injection: the service never creates its own repository."""
    class FakeEnrollments:
        def count_for_student(self, student_id):
            return 1  # pretend the student has enrollments

    students = StudentRepository()
    service = StudentService(students, FakeEnrollments(), UserRepository())
    s = service.create_student("A", "a@b.co")
    with pytest.raises(Conflict):
        service.delete_student(s.id)


# ---- accounts and OAuth without HTTP -----------------------------------------
def _oauth():
    from app.repositories.oauth_repositories import (
        AuthorizationCodeRepository, OAuthClientRepository, RefreshTokenRepository)
    from app.security.passwords import PasswordHasher
    from app.security.tokens import TokenService
    from app.services.auth_service import AuthService
    from app.services.oauth_service import OAuthService
    students, users = StudentRepository(), UserRepository()
    hasher = PasswordHasher("pbkdf2:sha256:1000")
    auth = AuthService(users, students, hasher)
    oauth = OAuthService(OAuthClientRepository(), AuthorizationCodeRepository(), RefreshTokenRepository(),
                         auth, TokenService("k" * 40), hasher)
    oauth.register_client("web", "Web", "secret-secret-secret", ["https://app.example/cb"],
                          ["password", "authorization_code", "refresh_token", "client_credentials"],
                          ["profile", "courses:read", "courses:write"])
    return auth, oauth


def _verified(auth, user):
    """Registration leaves the email unverified; sign-in needs it verified."""
    user.email_verified = True
    auth.users.save(user)


def test_register_and_verify_credentials_without_http():
    auth, _ = _oauth()
    user = auth.register("Salma", "s@b.co", "Passw0rdOK")
    assert user.role == "student" and user.password_hash != "Passw0rdOK"  # stored hashed
    assert auth.verify_credentials("S@B.co ", "Passw0rdOK").id == user.id
    assert auth.verify_credentials("s@b.co", "nope") is None
    assert auth.verify_credentials("ghost@b.co", "nope") is None


def test_password_grant_then_authenticate_without_http():
    auth, oauth = _oauth()
    _verified(auth, auth.register("Salma", "s@b.co", "Passw0rdOK"))
    client = oauth.authenticate_client("web", "secret-secret-secret")
    tokens = oauth.token(client, {"grant_type": "password", "username": "s@b.co", "password": "Passw0rdOK",
                                  "scope": "profile courses:write"})
    principal = oauth.authenticate_access_token(tokens["access_token"])
    assert principal.user.email == "s@b.co"
    assert principal.scopes == {"profile"}  # courses:write is an admin scope


def test_refresh_rotation_and_reuse_detection_without_http():
    from app.errors import OAuthError
    auth, oauth = _oauth()
    _verified(auth, auth.register("Salma", "s@b.co", "Passw0rdOK"))
    client = oauth.authenticate_client("web", "secret-secret-secret")
    first = oauth.token(client, {"grant_type": "password", "username": "s@b.co", "password": "Passw0rdOK"})
    second = oauth.token(client, {"grant_type": "refresh_token", "refresh_token": first["refresh_token"]})
    with pytest.raises(OAuthError):
        oauth.token(client, {"grant_type": "refresh_token", "refresh_token": first["refresh_token"]})
    with pytest.raises(OAuthError):  # the whole family is dead now
        oauth.token(client, {"grant_type": "refresh_token", "refresh_token": second["refresh_token"]})


def test_client_authentication_without_http():
    from app.errors import OAuthError
    _, oauth = _oauth()
    assert oauth.authenticate_client("web", "secret-secret-secret").client_id == "web"
    for client_id, secret in [("web", "wrong"), ("web", None), ("ghost", "x"), (None, None)]:
        with pytest.raises(OAuthError) as err:
            oauth.authenticate_client(client_id, secret)
        assert err.value.error == "invalid_client" and err.value.status == 401


def test_pkce_matches_the_rfc_7636_example():
    from app.security.pkce import challenge_for, is_valid_challenge, is_valid_verifier
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"      # RFC 7636, appendix B
    assert challenge_for(verifier) == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    assert is_valid_verifier(verifier) and is_valid_challenge(challenge_for(verifier))
    assert not is_valid_verifier("short") and not is_valid_verifier("x" * 129) and not is_valid_verifier(None)


def test_ensure_admin_is_idempotent():
    auth, _ = _oauth()
    first = auth.ensure_admin("admin@b.co", "Admin#Pass123")
    again = auth.ensure_admin("admin@b.co", "SomethingElse1")
    assert first.id == again.id and len(auth.users.list()) == 1 and first.role == "admin"


def test_policies():
    from app.domain.user import User
    from app.errors import Forbidden
    from app.security.policies import ensure_admin, ensure_owner_or_admin
    admin = User("A", "a@b.co", "h", "admin")
    student = User("S", "s@b.co", "h", "student", student_id=7)
    ensure_admin(admin)
    ensure_owner_or_admin(admin, 99)
    ensure_owner_or_admin(student, 7)
    with pytest.raises(Forbidden):
        ensure_admin(student)
    with pytest.raises(Forbidden):
        ensure_owner_or_admin(student, 8)
