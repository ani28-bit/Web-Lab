import logging

from app.domain.student import Student
from app.domain.user import ADMIN, STUDENT, User
from app.errors import Conflict, NotFound, Unauthorized

log = logging.getLogger(__name__)


class AuthService:
    def __init__(self, users, students, hasher, tokens):
        self.users = users
        self.students = students
        self.hasher = hasher
        self.tokens = tokens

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
                                    password_hash=self.hasher.hash(password)))
        log.info("admin account created id=%s", admin.id)
        return admin

    def login(self, email, password):
        user = self.users.find_by_email(email)
        if user is None:
            self.hasher.verify_unknown_user(password)  # same cost as a real check
            valid = False
        else:
            valid = self.hasher.verify(user.password_hash, password)
        if not valid:
            # Same message for "no such email" and "wrong password": no user enumeration.
            log.warning("login failed")
            raise Unauthorized("Invalid email or password")
        log.info("login succeeded user=%s", user.id)
        return {
            "accessToken": self.tokens.issue_access(user),
            "refreshToken": self.tokens.issue_refresh(user),
            "tokenType": "Bearer",
            "expiresIn": self.tokens.access_expires_in,
            "user": user,
        }

    def refresh(self, refresh_token):
        user = self._user_from_token(refresh_token, "refresh")
        log.info("access token refreshed user=%s", user.id)
        return {"accessToken": self.tokens.issue_access(user),
                "tokenType": "Bearer", "expiresIn": self.tokens.access_expires_in}

    def authenticate(self, access_token):
        return self._user_from_token(access_token, "access")

    def get_user(self, user_id):
        user = self.users.get(user_id)
        if user is None:
            raise NotFound(f"User {user_id} does not exist")
        return user

    def list_users(self):
        return self.users.list()

    def _user_from_token(self, token, token_type):
        claims = self.tokens.decode(token, token_type)
        try:
            user = self.users.get(int(claims["sub"]))
        except ValueError:
            raise Unauthorized("Invalid token") from None
        if user is None:  # account deleted after the token was issued
            raise Unauthorized("Invalid token")
        return user
