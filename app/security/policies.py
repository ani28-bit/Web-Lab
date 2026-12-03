"""Who may do what. Pure functions, easy to unit test."""
from app.domain.user import ADMIN
from app.errors import Forbidden


def is_admin(user):
    return user.role == ADMIN


def ensure_admin(user):
    if not is_admin(user):
        raise Forbidden("This action requires the admin role")


def ensure_owner_or_admin(user, student_id):
    """Object-level rule: a student may only touch their own records."""
    if not is_admin(user) and user.student_id != student_id:
        raise Forbidden("You may only access your own records")
