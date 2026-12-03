from flask import Blueprint, current_app, jsonify

from app.routes.helpers import created, json_body
from app.schemas import parse_login, parse_refresh, parse_register
from app.security.http import current_user, login_required

bp = Blueprint("auth", __name__, url_prefix="/auth")


def _service():
    return current_app.extensions["auth_service"]


def user_view(u):
    """Never includes the password hash."""
    return {"id": u.id, "name": u.name, "email": u.email, "role": u.role, "studentId": u.student_id}


@bp.post("/register")
def register():
    data = parse_register(json_body())
    user = _service().register(**data)
    return created(user_view(user), "users.get_user", user_id=user.id)


@bp.post("/login")
def login():
    data = parse_login(json_body())
    result = _service().login(**data)
    result["user"] = user_view(result["user"])
    return jsonify(result)


@bp.post("/refresh")
def refresh():
    data = parse_refresh(json_body())
    return jsonify(_service().refresh(data["refreshToken"]))


@bp.get("/me")
@login_required
def me():
    return jsonify(user_view(current_user()))
