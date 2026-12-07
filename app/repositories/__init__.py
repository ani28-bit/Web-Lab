from typing import NamedTuple

from app.repositories.course_repository import CourseRepository
from app.repositories.enrollment_repository import EnrollmentRepository
from app.repositories.oauth_repositories import (
    AuthorizationCodeRepository,
    OAuthClientRepository,
    RefreshTokenRepository,
)
from app.repositories.sqlite_repositories import (
    SqliteAuthorizationCodeRepository,
    SqliteCourseRepository,
    SqliteDatabase,
    SqliteEnrollmentRepository,
    SqliteOAuthClientRepository,
    SqliteOneTimeCodeRepository,
    SqliteRefreshTokenRepository,
    SqliteStudentRepository,
    SqliteUserRepository,
)
from app.repositories.student_repository import StudentRepository
from app.repositories.user_repository import UserRepository
from app.repositories.verification_repository import OneTimeCodeRepository


class Repositories(NamedTuple):
    students: object
    courses: object
    enrollments: object
    users: object
    clients: object
    codes: object
    refresh_tokens: object
    one_time_codes: object


def build_repositories(config):
    """The one place that chooses the storage implementation (STORAGE setting)."""
    if config.STORAGE == "sqlite":
        db = SqliteDatabase(config.DATABASE_PATH)
        return Repositories(
            SqliteStudentRepository(db), SqliteCourseRepository(db), SqliteEnrollmentRepository(db),
            SqliteUserRepository(db), SqliteOAuthClientRepository(db),
            SqliteAuthorizationCodeRepository(db), SqliteRefreshTokenRepository(db),
            SqliteOneTimeCodeRepository(db))
    return Repositories(
        StudentRepository(), CourseRepository(), EnrollmentRepository(), UserRepository(),
        OAuthClientRepository(), AuthorizationCodeRepository(), RefreshTokenRepository(),
        OneTimeCodeRepository())
