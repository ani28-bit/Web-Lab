from app.repositories.course_repository import CourseRepository
from app.repositories.enrollment_repository import EnrollmentRepository
from app.repositories.sqlite_repositories import (
    SqliteCourseRepository,
    SqliteDatabase,
    SqliteEnrollmentRepository,
    SqliteStudentRepository,
    SqliteUserRepository,
)
from app.repositories.student_repository import StudentRepository
from app.repositories.user_repository import UserRepository


def build_repositories(config):
    """The one place that chooses the storage implementation (STORAGE setting).
    Returns (students, courses, enrollments, users)."""
    if config.STORAGE == "sqlite":
        db = SqliteDatabase(config.DATABASE_PATH)
        return (SqliteStudentRepository(db), SqliteCourseRepository(db),
                SqliteEnrollmentRepository(db), SqliteUserRepository(db))
    return StudentRepository(), CourseRepository(), EnrollmentRepository(), UserRepository()
