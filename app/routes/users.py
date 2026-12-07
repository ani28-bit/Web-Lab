from flask import Blueprint, current_app, jsonify

from app.domain.user import ADMIN
from app.routes.auth import user_view
from app.security.http import protected

bp = Blueprint("users", __name__, url_prefix="/users")


def _service():
    return current_app.extensions["auth_service"]


@bp.get("")
@protected("users:read", roles=(ADMIN,))
def list_users():
    items = [user_view(u) for u in _service().list_users()]
    return jsonify({"items": items, "count": len(items)})


@bp.get("/<int:user_id>")
@protected("users:read", roles=(ADMIN,))
def get_user(user_id):
    return jsonify(user_view(_service().get_user(user_id)))
