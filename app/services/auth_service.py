import logging

from app.domain.student import Student
from app.domain.user import ADMIN, STUDENT, User
from app.errors import Conflict, NotFound

log = logging.getLogger(__name__)


class AuthService:
    """Accounts: register, check a password. Tokens are issued by OAuthService."""

    def __init__(self, users, students, hasher):
        self.users = users
        self.students = students
        self.hasher = hasher

    def register(self, name, email, password):
        """Self-registration always creates a *student*; a client can never pick a role."""
        if self.users.find_by_email(email) or self.students.find_by_email(email):
            raise Conflict("An account with this email already exists")
        student = self.students.add(Student(name=name, email=email))
        user = self.users.add(User(name=name, email=email, role=STUDENT, student_id=student.id,
                                   password_hash=self.hasher.hash(password)))
        log.info("user registered id=%s role=%s student=%s", user.id, user.role, student.id)
        return user

    def ensure_admin(self, email, password):
        """Create the first admin from settings. Does nothing if it already exists."""
        existing = self.users.find_by_email(email)
        if existing:
            return existing
        admin = self.users.add(User(name="Administrator", email=email, role=ADMIN,
                                    password_hash=self.hasher.hash(password), email_verified=True))
        log.info("admin account created id=%s", admin.id)
        return admin

    def verify_credentials(self, email, password):
        """The user if email and password match, else None (same cost either way)."""
        user = self.users.find_by_email(email.strip().lower())
        if user is None:
            self.hasher.verify_unknown_user(password)
            return None
        return user if self.hasher.verify(user.password_hash, password) else None

    def get_user(self, user_id):
        user = self.users.get(user_id)
        if user is None:
            raise NotFound(f"User {user_id} does not exist")
        return user

    def list_users(self):
        return self.users.list()
