# Architecture note

| Layer | Files | Job | Imports Flask? |
|---|---|---|---|
| Web / handlers | `app/routes/*.py`, `app/schemas.py`, `app/routes/helpers.py` | HTTP in, method call, HTTP out. `schemas.py` validates untrusted input. | Yes (routes), no (schemas) |
| Service | `app/services/*.py` | One use case each (`enroll`, `drop`, `create_course` ...). Coordinates domain and repositories. Logs events. | No |
| Domain | `app/domain/*.py` | Entities and rules true everywhere: `Course.reserve_seat()` (no seats left), `Course.change_seats()` (not below enrolled). | No |
| Repository | `app/repositories/*.py` | The only storage code. In-memory or SQLite, chosen by `STORAGE`. | No |
| Security (OAuth 2.0) | `app/services/oauth_service.py` (grants, scopes, PKCE, rotation), `app/services/auth_service.py` (accounts), `app/security/tokens.py` (access-token JWT), `passwords.py`, `pkce.py`, `policies.py`, `principal.py`, `app/security/http.py` (`@protected(scope, roles)`), `app/routes/oauth.py` (authorize, token, revoke, metadata), `app/routes/auth.py`, `users.py`, `app/templates/` | The authorization server and the bearer-token checks. Everything except `security/http.py`, the routes and the templates is free of Flask. | `http.py`, routes only |
| Cross-cutting | `app/config.py`, `app/errors.py`, `app/error_handlers.py`, `app/middleware.py`, `app/logging_config.py` | Settings, error types, RFC 9457 responses, request ID + access log, logging setup. | Only `error_handlers`, `middleware` |
| Composition root | `app/__init__.py` (`create_app`) | The one place where config is read, objects are created and wired, blueprints registered. | Yes |

## Rules the code follows
- Handlers contain no SQL and no business rules.
- Services raise `NotFound`, `Conflict`, `ValidationFailed`; they never build HTTP responses.
- One error handler turns every failure into `application/problem+json`; unexpected errors become a bare 500 and the stack trace goes to the log.
- Services receive repositories (and `max_seats`) through their constructors.

## Security flow
**Getting a token** (`routes/oauth.py` to `OAuthService`)
1. The client authenticates (HTTP Basic or body). `authenticate_client` checks the secret (confidential) or just the id (public).
2. `OAuthService.token` picks the handler for `grant_type`: password, authorization_code (PKCE), refresh_token (rotation), client_credentials.
3. The granted scopes are the requested ones, cut down to what the client may ask for and what the user's role allows.
4. `TokenService` signs the access-token JWT; the refresh token is random and only its hash is stored.
5. Any `OAuthError` is turned into the standard `{"error": ...}` body by `error_handlers.py`.

**Using a token** (`security/http.py`)
1. `@protected("courses:write", roles=(ADMIN,))` reads `Authorization: Bearer <token>`.
2. `OAuthService.authenticate_access_token` verifies the JWT (signature, expiry, issuer, audience, type), loads the user, and caps the scopes to the user's role.
3. Missing or bad token raises `Unauthorized` (401). A missing scope raises `InsufficientScope` (403). A wrong role raises `Forbidden` (403). Object-level rules (`ensure_owner_or_admin`) run in the handler once the target is known.
4. The central error handler turns these into problem+json with an RFC 6750 `WWW-Authenticate` header.

## Request walk-through: `POST /enrollments`
1. `middleware.assign_request_id` sets the request ID.
2. Router matches `routes/enrollments.py: enroll()`; `@protected("enrollments:write")` checks the token (401) and the scope (403).
3. `schemas.parse_enrollment` validates `studentId` / `courseId` (422 with field errors).
4. `ensure_owner_or_admin` lets a student enroll only themselves (403). `EnrollmentService.enroll` loads student and course (404), rejects duplicates (409), calls `Course.reserve_seat()` (409 when full), saves, logs.
5. Handler returns 201 with a `Location` header.
6. `middleware.finish_request` adds `X-Request-ID`, writes the access log line.
Any exception on the way is caught by `error_handlers.py`.

## Changing storage (already done once)
`app/repositories/` holds two interchangeable implementations: in-memory (`student_repository.py`, `course_repository.py`, `enrollment_repository.py`, `user_repository.py`, `oauth_repositories.py`) and SQLite (`sqlite_repositories.py`). `build_repositories(config)` picks one from the `STORAGE` setting. Moving from memory to SQLite changed **no** service, domain, route or schema file: only files in `app/repositories/` were added or edited (plus the `STORAGE` / `DATABASE_PATH` settings in `config.py` and passing `config` into `build_repositories`). The unchanged API tests run against both backends and pass.

## Email verification and password reset

| Piece | File | Job |
|---|---|---|
| `OneTimeCode` | `app/domain/verification.py` | A hashed, expiring code for one purpose (`verify_email`, `reset_password`) and one email |
| `VerificationService` | `app/services/verification_service.py` | Issues, checks and consumes codes; verifies emails; resets passwords; revokes refresh tokens |
| `*MailSender` | `app/services/mail_service.py` | `console`, `memory` and `smtp` senders behind one `send(to, subject, body)` method |
| `OneTimeCodeRepository` | `app/repositories/verification_repository.py`, `sqlite_repositories.py` | One live code per purpose and email, same contract on both backends |
| Routes | `app/routes/auth.py` (`/auth/verify-email`, `/resend-verification`, `/forgot-password`, `/reset-password`), `app/routes/dev.py` | HTTP only; `dev.py` exists only with `MAIL_BACKEND=memory` |

`AuthService.verify_credentials` only checks the password. The "email must be verified" rule lives where tokens or codes are issued (`OAuthService._password_grant` and the `/oauth/authorize` form), after the password was proven correct, so an unverified state is never revealed to someone guessing passwords.
