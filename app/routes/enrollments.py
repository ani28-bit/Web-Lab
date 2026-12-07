from flask import Blueprint, current_app, jsonify, request

from app.domain.user import STUDENT
from app.errors import Forbidden
from app.routes.helpers import created, json_body, no_content
from app.schemas import parse_enrollment, parse_enrollment_filters
from app.security.http import current_user, protected
from app.security.policies import ensure_owner_or_admin

bp = Blueprint("enrollments", __name__, url_prefix="/enrollments")


def _service():
    return current_app.extensions["enrollment_service"]


def _view(e):
    return {"id": e.id, "studentId": e.student_id, "courseId": e.course_id}


@bp.post("")
@protected("enrollments:write")
def enroll():
    data = parse_enrollment(json_body())
    ensure_owner_or_admin(current_user(), data["student_id"])  # students enroll only themselves
    enrollment = _service().enroll(data["student_id"], data["course_id"])
    return created(_view(enrollment), "enrollments.get_enrollment", enrollment_id=enrollment.id)


@bp.get("")
@protected("enrollments:read")
def list_enrollments():
    filters = parse_enrollment_filters(request.args)
    user = current_user()
    if user.role == STUDENT:
        if filters.get("student_id") not in (None, user.student_id):
            raise Forbidden("You may only list your own enrollments")
        filters["student_id"] = user.student_id  # students always see only their own
    items = [_view(e) for e in _service().list_enrollments(**filters)]
    return jsonify({"items": items, "count": len(items)})


@bp.get("/<int:enrollment_id>")
@protected("enrollments:read")
def get_enrollment(enrollment_id):
    enrollment = _service().get_enrollment(enrollment_id)
    ensure_owner_or_admin(current_user(), enrollment.student_id)
    return jsonify(_view(enrollment))


@bp.delete("/<int:enrollment_id>")
@protected("enrollments:write")
def drop_enrollment(enrollment_id):
    enrollment = _service().get_enrollment(enrollment_id)
    ensure_owner_or_admin(current_user(), enrollment.student_id)
    _service().drop(enrollment_id)
    return no_content()
