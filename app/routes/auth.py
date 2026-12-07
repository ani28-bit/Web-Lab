from flask import Blueprint, current_app, jsonify

from app.routes.helpers import json_body
from app.schemas import (
    parse_email,
    parse_email_verification,
    parse_password_reset,
    parse_registration,
)

bp = Blueprint("auth", __name__, url_prefix="/auth")


def _service():
    return current_app.extensions["auth_service"]


@bp.post("/register")
def register():
    data = parse_registration(json_body())
    _service().register(**data)
    return jsonify({"message": "Verification code sent to your email"}), 202


@bp.post("/verify-email")
def verify_email():
    _service().verify_email(**parse_email_verification(json_body()))
    return jsonify({"message": "Email verified"})


@bp.post("/resend-verification")
def resend_verification():
    _service().resend_verification_code(**parse_email(json_body()))
    return jsonify({
        "message": "If the account is awaiting verification, a code has been sent"
    }), 202


@bp.post("/forgot-password")
def forgot_password():
    data = parse_email(json_body())
    _service().request_password_reset(**data)
    return jsonify({
        "message": "If the account exists, password reset instructions have been sent"
    }), 202


@bp.post("/reset-password")
def reset_password():
    _service().reset_password(**parse_password_reset(json_body()))
    return jsonify({"message": "Password reset successfully"})
