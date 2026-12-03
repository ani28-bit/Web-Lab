from dataclasses import dataclass

ADMIN = "admin"
STUDENT = "student"


@dataclass
class User:
    name: str
    email: str
    password_hash: str
    role: str
    student_id: int | None = None  # the student profile a student account owns
    id: int | None = None
