from flask import Blueprint, current_app, jsonify, request

from app.routes.helpers import accepted, created, json_body
from app.schemas import (
    parse_email_only, parse_register, parse_reset_password, parse_verify_email,
)
from app.security.http import current_user, protected

bp = Blueprint("auth", __name__, url_prefix="/auth")


def _service():
    return current_app.extensions["auth_service"]


def user_view(u):
    """Never includes the password hash."""
    return {"id": u.id, "name": u.name, "email": u.email, "role": u.role, "studentId": u.student_id,
            "emailVerified": u.email_verified}


def _verification():
    return current_app.extensions["verification_service"]


@bp.post("/register")
def register():
    """Account creation (OAuth itself does not define registration). The account cannot sign in until
    the 6-digit code emailed here is sent to /auth/verify-email."""
    data = parse_register(json_body())
    user = _service().register(**data)
    _verification().send_verification(user)
    body = user_view(user)
    body["message"] = "Account created. Enter the 6-digit code we emailed you at POST /auth/verify-email."
    return created(body, "users.get_user", user_id=user.id)


@bp.post("/verify-email")
def verify_email():
    data = parse_verify_email(json_body())
    user = _verification().verify_email(**data)
    return jsonify({"message": "Email verified. You can now sign in.", "emailVerified": user.email_verified})


@bp.post("/resend-verification")
def resend_verification():
    """Same answer whether or not the email has an account (no account enumeration)."""
    _verification().resend_verification(**parse_email_only(json_body()))
    return accepted("If this email belongs to an account that still needs verification, a new code was sent.")


@bp.post("/forgot-password")
def forgot_password():
    """Same answer whether or not the email has an account (no account enumeration)."""
    _verification().forgot_password(**parse_email_only(json_body()))
    return accepted("If an account exists for this email, a password reset code was sent.")


@bp.post("/reset-password")
def reset_password():
    data = parse_reset_password(json_body())
    _verification().reset_password(**data)
    return jsonify({"message": "Password changed. Sign in again with the new password."})


@bp.get("/me")
@protected("profile")
def me():
    return jsonify(user_view(current_user()))
