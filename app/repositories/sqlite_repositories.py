"""SQLite storage. Same method names as the in-memory repositories, so the
services, domain and routes do not change. Standard library only (sqlite3).
Every query is parameterised: user data never becomes part of the SQL text."""
import sqlite3
import threading

from app.domain.course import Course
from app.domain.enrollment import Enrollment
from app.domain.student import Student
from app.domain.user import User

_SCHEMA = """
CREATE TABLE IF NOT EXISTS students (
    id    INTEGER PRIMARY KEY AUTOINCREMENT,
    name  TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS courses (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    code     TEXT NOT NULL UNIQUE,
    title    TEXT NOT NULL,
    seats    INTEGER NOT NULL CHECK (seats >= 1),
    enrolled INTEGER NOT NULL DEFAULT 0 CHECK (enrolled >= 0)
);
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('admin', 'student')),
    student_id    INTEGER REFERENCES students(id)
);
CREATE TABLE IF NOT EXISTS enrollments (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES students(id),
    course_id  INTEGER NOT NULL REFERENCES courses(id),
    UNIQUE (student_id, course_id)
);
"""


class SqliteDatabase:
    """One shared connection. The lock makes it safe for a threaded server."""

    def __init__(self, path):
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(_SCHEMA)
        self._lock = threading.RLock()

    def execute(self, sql, params=()):
        with self._lock, self._conn:  # commits on success, rolls back on error
            return self._conn.execute(sql, params)

    def query(self, sql, params=()):
        with self._lock:
            return self._conn.execute(sql, params).fetchall()


class SqliteStudentRepository:
    def __init__(self, db):
        self.db = db

    def add(self, student):
        cur = self.db.execute("INSERT INTO students (name, email) VALUES (?, ?)",
                              (student.name, student.email))
        student.id = cur.lastrowid
        return student

    def get(self, student_id):
        rows = self.db.query("SELECT * FROM students WHERE id = ?", (student_id,))
        return self._to_entity(rows[0]) if rows else None

    def save(self, student):
        self.db.execute("UPDATE students SET name = ?, email = ? WHERE id = ?",
                        (student.name, student.email, student.id))
        return student

    def delete(self, student_id):
        self.db.execute("DELETE FROM students WHERE id = ?", (student_id,))

    def find_by_email(self, email):
        rows = self.db.query("SELECT * FROM students WHERE email = ?", (email,))
        return self._to_entity(rows[0]) if rows else None

    def list(self):
        return [self._to_entity(r) for r in self.db.query("SELECT * FROM students ORDER BY id")]

    @staticmethod
    def _to_entity(row):
        return Student(id=row["id"], name=row["name"], email=row["email"])


class SqliteCourseRepository:
    def __init__(self, db):
        self.db = db

    def add(self, course):
        cur = self.db.execute(
            "INSERT INTO courses (code, title, seats, enrolled) VALUES (?, ?, ?, ?)",
            (course.code, course.title, course.seats, course.enrolled))
        course.id = cur.lastrowid
        return course

    def get(self, course_id):
        rows = self.db.query("SELECT * FROM courses WHERE id = ?", (course_id,))
        return self._to_entity(rows[0]) if rows else None

    def save(self, course):
        self.db.execute(
            "UPDATE courses SET code = ?, title = ?, seats = ?, enrolled = ? WHERE id = ?",
            (course.code, course.title, course.seats, course.enrolled, course.id))
        return course

    def delete(self, course_id):
        self.db.execute("DELETE FROM courses WHERE id = ?", (course_id,))

    def find_by_code(self, code):
        rows = self.db.query("SELECT * FROM courses WHERE code = ?", (code,))
        return self._to_entity(rows[0]) if rows else None

    def list(self, only_available=False):
        sql = "SELECT * FROM courses"
        if only_available:
            sql += " WHERE seats > enrolled"
        return [self._to_entity(r) for r in self.db.query(sql + " ORDER BY id")]

    @staticmethod
    def _to_entity(row):
        return Course(id=row["id"], code=row["code"], title=row["title"],
                      seats=row["seats"], enrolled=row["enrolled"])


class SqliteEnrollmentRepository:
    def __init__(self, db):
        self.db = db

    def add(self, enrollment):
        cur = self.db.execute("INSERT INTO enrollments (student_id, course_id) VALUES (?, ?)",
                              (enrollment.student_id, enrollment.course_id))
        enrollment.id = cur.lastrowid
        return enrollment

    def get(self, enrollment_id):
        rows = self.db.query("SELECT * FROM enrollments WHERE id = ?", (enrollment_id,))
        return self._to_entity(rows[0]) if rows else None

    def save(self, enrollment):
        self.db.execute("UPDATE enrollments SET student_id = ?, course_id = ? WHERE id = ?",
                        (enrollment.student_id, enrollment.course_id, enrollment.id))
        return enrollment

    def delete(self, enrollment_id):
        self.db.execute("DELETE FROM enrollments WHERE id = ?", (enrollment_id,))

    def list(self, student_id=None, course_id=None):
        conditions, params = [], []
        if student_id is not None:
            conditions.append("student_id = ?")
            params.append(student_id)
        if course_id is not None:
            conditions.append("course_id = ?")
            params.append(course_id)
        sql = "SELECT * FROM enrollments"
        if conditions:  # fixed text only; the values are bound parameters
            sql += " WHERE " + " AND ".join(conditions)
        return [self._to_entity(r) for r in self.db.query(sql + " ORDER BY id", params)]

    def exists(self, student_id, course_id):
        rows = self.db.query(
            "SELECT 1 FROM enrollments WHERE student_id = ? AND course_id = ? LIMIT 1",
            (student_id, course_id))
        return bool(rows)

    def count_for_student(self, student_id):
        return self.db.query("SELECT COUNT(*) AS n FROM enrollments WHERE student_id = ?",
                             (student_id,))[0]["n"]

    def count_for_course(self, course_id):
        return self.db.query("SELECT COUNT(*) AS n FROM enrollments WHERE course_id = ?",
                             (course_id,))[0]["n"]

    @staticmethod
    def _to_entity(row):
        return Enrollment(id=row["id"], student_id=row["student_id"], course_id=row["course_id"])


class SqliteUserRepository:
    def __init__(self, db):
        self.db = db

    def add(self, user):
        cur = self.db.execute(
            "INSERT INTO users (name, email, password_hash, role, student_id) VALUES (?, ?, ?, ?, ?)",
            (user.name, user.email, user.password_hash, user.role, user.student_id))
        user.id = cur.lastrowid
        return user

    def get(self, user_id):
        rows = self.db.query("SELECT * FROM users WHERE id = ?", (user_id,))
        return self._to_entity(rows[0]) if rows else None

    def save(self, user):
        self.db.execute(
            "UPDATE users SET name = ?, email = ?, password_hash = ?, role = ?, student_id = ? WHERE id = ?",
            (user.name, user.email, user.password_hash, user.role, user.student_id, user.id))
        return user

    def delete(self, user_id):
        self.db.execute("DELETE FROM users WHERE id = ?", (user_id,))

    def delete_by_student_id(self, student_id):
        self.db.execute("DELETE FROM users WHERE student_id = ?", (student_id,))

    def find_by_email(self, email):
        rows = self.db.query("SELECT * FROM users WHERE email = ?", (email,))
        return self._to_entity(rows[0]) if rows else None

    def list(self):
        return [self._to_entity(r) for r in self.db.query("SELECT * FROM users ORDER BY id")]

    @staticmethod
    def _to_entity(row):
        return User(id=row["id"], name=row["name"], email=row["email"],
                    password_hash=row["password_hash"], role=row["role"],
                    student_id=row["student_id"])
