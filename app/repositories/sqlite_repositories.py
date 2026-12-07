"""SQLite storage. Same method names as the in-memory repositories, so the
services, domain and routes do not change. Standard library only (sqlite3).
Every query is parameterised: user data never becomes part of the SQL text."""
import json
import sqlite3
import threading

from app.domain.course import Course
from app.domain.enrollment import Enrollment
from app.domain.oauth import AuthorizationCode, OAuthClient, RefreshToken
from app.domain.student import Student
from app.domain.user import User
from app.domain.verification import OneTimeCode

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
    student_id    INTEGER REFERENCES students(id),
    email_verified INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS oauth_clients (
    client_id     TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    secret_hash   TEXT,
    redirect_uris TEXT NOT NULL,
    grant_types   TEXT NOT NULL,
    scopes        TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS authorization_codes (
    code_hash      TEXT PRIMARY KEY,
    client_id      TEXT NOT NULL,
    user_id        INTEGER NOT NULL,
    redirect_uri   TEXT NOT NULL,
    scopes         TEXT NOT NULL,
    code_challenge TEXT NOT NULL,
    expires_at     REAL NOT NULL,
    used           INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS refresh_tokens (
    token_hash TEXT PRIMARY KEY,
    family_id  TEXT NOT NULL,
    client_id  TEXT NOT NULL,
    user_id    INTEGER NOT NULL,
    scopes     TEXT NOT NULL,
    expires_at REAL NOT NULL,
    revoked    INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS one_time_codes (
    purpose    TEXT NOT NULL,
    email      TEXT NOT NULL,
    code_hash  TEXT NOT NULL,
    expires_at REAL NOT NULL,
    sent_at    REAL NOT NULL,
    attempts   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (purpose, email)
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
        self._migrate()
        self._lock = threading.RLock()

    def _migrate(self):
        """Databases created before email verification existed have no email_verified column.
        Their accounts are trusted as already verified (they could sign in before)."""
        columns = {row["name"] for row in self._conn.execute("PRAGMA table_info(users)")}
        if "email_verified" not in columns:
            with self._conn:
                self._conn.execute("ALTER TABLE users ADD COLUMN email_verified INTEGER NOT NULL DEFAULT 1")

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
            "INSERT INTO users (name, email, password_hash, role, student_id, email_verified) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (user.name, user.email, user.password_hash, user.role, user.student_id,
             int(user.email_verified)))
        user.id = cur.lastrowid
        return user

    def get(self, user_id):
        rows = self.db.query("SELECT * FROM users WHERE id = ?", (user_id,))
        return self._to_entity(rows[0]) if rows else None

    def save(self, user):
        self.db.execute(
            "UPDATE users SET name = ?, email = ?, password_hash = ?, role = ?, student_id = ?, "
            "email_verified = ? WHERE id = ?",
            (user.name, user.email, user.password_hash, user.role, user.student_id,
             int(user.email_verified), user.id))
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
                    student_id=row["student_id"], email_verified=bool(row["email_verified"]))


class SqliteOAuthClientRepository:
    def __init__(self, db):
        self.db = db

    def upsert(self, client):
        self.db.execute(
            "INSERT OR REPLACE INTO oauth_clients "
            "(client_id, name, secret_hash, redirect_uris, grant_types, scopes) VALUES (?, ?, ?, ?, ?, ?)",
            (client.client_id, client.name, client.secret_hash, json.dumps(client.redirect_uris),
             json.dumps(client.grant_types), json.dumps(client.scopes)))

    def get(self, client_id):
        rows = self.db.query("SELECT * FROM oauth_clients WHERE client_id = ?", (client_id,))
        if not rows:
            return None
        r = rows[0]
        return OAuthClient(client_id=r["client_id"], name=r["name"], secret_hash=r["secret_hash"],
                           redirect_uris=json.loads(r["redirect_uris"]),
                           grant_types=json.loads(r["grant_types"]), scopes=json.loads(r["scopes"]))


class SqliteAuthorizationCodeRepository:
    def __init__(self, db):
        self.db = db

    def add(self, code):
        self.db.execute(
            "INSERT INTO authorization_codes (code_hash, client_id, user_id, redirect_uri, scopes, "
            "code_challenge, expires_at, used) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (code.code_hash, code.client_id, code.user_id, code.redirect_uri, json.dumps(code.scopes),
             code.code_challenge, code.expires_at, int(code.used)))

    def get(self, code_hash):
        rows = self.db.query("SELECT * FROM authorization_codes WHERE code_hash = ?", (code_hash,))
        if not rows:
            return None
        r = rows[0]
        return AuthorizationCode(code_hash=r["code_hash"], client_id=r["client_id"], user_id=r["user_id"],
                                 redirect_uri=r["redirect_uri"], scopes=json.loads(r["scopes"]),
                                 code_challenge=r["code_challenge"], expires_at=r["expires_at"],
                                 used=bool(r["used"]))

    def mark_used(self, code_hash):
        self.db.execute("UPDATE authorization_codes SET used = 1 WHERE code_hash = ?", (code_hash,))


class SqliteRefreshTokenRepository:
    def __init__(self, db):
        self.db = db

    def add(self, token):
        self.db.execute(
            "INSERT INTO refresh_tokens (token_hash, family_id, client_id, user_id, scopes, expires_at, revoked) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (token.token_hash, token.family_id, token.client_id, token.user_id,
             json.dumps(token.scopes), token.expires_at, int(token.revoked)))

    def get(self, token_hash):
        rows = self.db.query("SELECT * FROM refresh_tokens WHERE token_hash = ?", (token_hash,))
        return self._to_entity(rows[0]) if rows else None

    def revoke(self, token_hash):
        self.db.execute("UPDATE refresh_tokens SET revoked = 1 WHERE token_hash = ?", (token_hash,))

    def revoke_family(self, family_id):
        self.db.execute("UPDATE refresh_tokens SET revoked = 1 WHERE family_id = ?", (family_id,))

    def revoke_all_for_user(self, user_id):
        self.db.execute("UPDATE refresh_tokens SET revoked = 1 WHERE user_id = ?", (user_id,))

    def list_for_user(self, user_id):
        rows = self.db.query("SELECT * FROM refresh_tokens WHERE user_id = ? ORDER BY rowid", (user_id,))
        return [self._to_entity(r) for r in rows]

    @staticmethod
    def _to_entity(r):
        return RefreshToken(token_hash=r["token_hash"], family_id=r["family_id"], client_id=r["client_id"],
                            user_id=r["user_id"], scopes=json.loads(r["scopes"]),
                            expires_at=r["expires_at"], revoked=bool(r["revoked"]))


class SqliteOneTimeCodeRepository:
    def __init__(self, db):
        self.db = db

    def get(self, purpose, email):
        rows = self.db.query("SELECT * FROM one_time_codes WHERE purpose = ? AND email = ?", (purpose, email))
        if not rows:
            return None
        r = rows[0]
        return OneTimeCode(purpose=r["purpose"], email=r["email"], code_hash=r["code_hash"],
                           expires_at=r["expires_at"], sent_at=r["sent_at"], attempts=r["attempts"])

    def put(self, code):
        self.db.execute(
            "INSERT OR REPLACE INTO one_time_codes (purpose, email, code_hash, expires_at, sent_at, attempts) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (code.purpose, code.email, code.code_hash, code.expires_at, code.sent_at, code.attempts))

    def delete(self, purpose, email):
        self.db.execute("DELETE FROM one_time_codes WHERE purpose = ? AND email = ?", (purpose, email))
