from flask import Flask, config, jsonify
from itsdangerous import URLSafeTimedSerializer

from app.config import Config
from app.domain.oauth import SCOPES
from app.error_handlers import register_error_handlers
from app.logging_config import configure_logging
from app.middleware import register_request_hooks
from app.repositories import build_repositories
from app.routes import auth, courses, dev, enrollments, oauth, students, users
from app.security.passwords import PasswordHasher
from app.security.tokens import TokenService
from app.services.auth_service import AuthService
from app.services.course_service import CourseService
from app.services.enrollment_service import EnrollmentService
from app.services.mail_service import build_mailer
from app.services.oauth_service import (
    GRANT_CLIENT, GRANT_CODE, GRANT_PASSWORD, GRANT_REFRESH, OAuthService,
)
from app.services.student_service import StudentService
from app.services.verification_service import VerificationService


def create_app(overrides=None):
    """Composition root: the only place that builds and connects objects."""
    config = Config(overrides)
    configure_logging(config.LOG_LEVEL)

    app = Flask(__name__)
    app.url_map.strict_slashes = False
    app.config["MAX_CONTENT_LENGTH"] = config.MAX_BODY_BYTES
    app.json.sort_keys = False
    app.extensions["config"] = config
    app.extensions["form_signer"] = URLSafeTimedSerializer(config.JWT_SECRET, salt="oauth-authorize-form")

    repos = build_repositories(config)
    hasher = PasswordHasher(config.PASSWORD_HASH_METHOD)
    tokens = TokenService(config.JWT_SECRET, config.ACCESS_TOKEN_MINUTES)

    auth_service = AuthService(repos.users, repos.students, hasher)
    oauth_service = OAuthService(repos.clients, repos.codes, repos.refresh_tokens, auth_service, tokens,
                                 hasher, config.REFRESH_TOKEN_DAYS, config.AUTH_CODE_SECONDS)
    mailer = build_mailer(config)
    app.extensions["mailer"] = mailer
    app.extensions["verification_service"] = VerificationService(
        repos.users, repos.one_time_codes, repos.refresh_tokens, hasher, mailer, config.JWT_SECRET,
        config.VERIFICATION_CODE_MINUTES, config.RESET_CODE_MINUTES, config.CODE_RESEND_SECONDS)
    app.extensions["auth_service"] = auth_service
    app.extensions["oauth_service"] = oauth_service
    app.extensions["student_service"] = StudentService(repos.students, repos.enrollments, repos.users)
    app.extensions["course_service"] = CourseService(repos.courses, repos.enrollments, config.MAX_SEATS)
    app.extensions["enrollment_service"] = EnrollmentService(repos.students, repos.courses, repos.enrollments)

    if config.ADMIN_EMAIL:
        auth_service.ensure_admin(config.ADMIN_EMAIL, config.ADMIN_PASSWORD)

    # Pre-registered OAuth clients (re-applied at every startup, so settings changes take effect).
    all_scopes = list(SCOPES)
    oauth_service.register_client(
        config.OAUTH_CLIENT_ID, "Enrollment API test client (confidential)", config.OAUTH_CLIENT_SECRET,
        config.OAUTH_REDIRECT_URIS, [GRANT_CODE, GRANT_REFRESH, GRANT_PASSWORD, GRANT_CLIENT], all_scopes)
    oauth_service.register_client(
        config.OAUTH_PUBLIC_CLIENT_ID, "Enrollment web app (public)", None,
        config.OAUTH_REDIRECT_URIS, [GRANT_CODE, GRANT_REFRESH], all_scopes)

    register_request_hooks(app)
    register_error_handlers(app)
    for module in (auth, users, students, courses, enrollments, oauth):
        app.register_blueprint(module.bp)
    app.register_blueprint(oauth.meta_bp)
    if config.APP_ENV == "development" or config.MAIL_BACKEND == "memory":
     app.register_blueprint(dev.bp)

    @app.get("/health")
    def health():
        return jsonify({"status": "ok", "env": config.APP_ENV})

    return app
