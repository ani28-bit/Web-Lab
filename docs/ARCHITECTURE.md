# Architecture note

| Layer | Files | Job | Imports Flask? |
|---|---|---|---|
| Web / handlers | `app/routes/*.py`, `app/schemas.py`, `app/routes/helpers.py` | HTTP in, method call, HTTP out. `schemas.py` validates untrusted input. | Yes (routes), no (schemas) |
| Service | `app/services/*.py` | One use case each (`enroll`, `drop`, `create_course` ...). Coordinates domain and repositories. Logs events. | No |
| Domain | `app/domain/*.py` | Entities and rules true everywhere: `Course.reserve_seat()` (no seats left), `Course.change_seats()` (not below enrolled). | No |
| Repository | `app/repositories/*.py` | The only storage code. In-memory or SQLite, chosen by `STORAGE`. | No |
| Security | `app/security/passwords.py` (hashing), `tokens.py` (JWT), `policies.py` (who may do what), `http.py` (Bearer header, `@login_required`, `@roles_required`), `app/services/auth_service.py` (register, login, refresh), `app/routes/auth.py`, `users.py` | Authentication and authorization. Everything except `http.py` and the routes is free of Flask. | `http.py`, routes only |
| Cross-cutting | `app/config.py`, `app/errors.py`, `app/error_handlers.py`, `app/middleware.py`, `app/logging_config.py` | Settings, error types, RFC 9457 responses, request ID + access log, logging setup. | Only `error_handlers`, `middleware` |
| Composition root | `app/__init__.py` (`create_app`) | The one place where config is read, objects are created and wired, blueprints registered. | Yes |

## Rules the code follows
- Handlers contain no SQL and no business rules.
- Services raise `NotFound`, `Conflict`, `ValidationFailed`; they never build HTTP responses.
- One error handler turns every failure into `application/problem+json`; unexpected errors become a bare 500 and the stack trace goes to the log.
- Services receive repositories (and `max_seats`) through their constructors.

## Security flow
1. `login_required` (in `security/http.py`) reads `Authorization: Bearer <token>`.
2. `AuthService.authenticate` has `TokenService` verify the JWT (signature, expiry, issuer, type), then loads the user from the repository.
3. `roles_required(ADMIN)` rejects other roles (403). Object-level rules (`ensure_owner_or_admin`) run inside the handler once the target is known.
4. Missing or bad token raises `Unauthorized` (401), wrong role or someone else's data raises `Forbidden` (403). The central error handler turns both into problem+json.

## Request walk-through: `POST /enrollments`
1. `middleware.assign_request_id` sets the request ID.
2. Router matches `routes/enrollments.py: enroll()`; `@login_required` checks the token (401).
3. `schemas.parse_enrollment` validates `studentId` / `courseId` (422 with field errors).
4. `ensure_owner_or_admin` lets a student enroll only themselves (403). `EnrollmentService.enroll` loads student and course (404), rejects duplicates (409), calls `Course.reserve_seat()` (409 when full), saves, logs.
5. Handler returns 201 with a `Location` header.
6. `middleware.finish_request` adds `X-Request-ID`, writes the access log line.
Any exception on the way is caught by `error_handlers.py`.

## Changing storage (already done once)
`app/repositories/` holds two interchangeable implementations: in-memory (`student_repository.py`, `course_repository.py`, `enrollment_repository.py`) and SQLite (`sqlite_repositories.py`). `build_repositories(config)` picks one from the `STORAGE` setting. Moving from memory to SQLite changed **no** service, domain, route or schema file: only files in `app/repositories/` were added or edited (plus the `STORAGE` / `DATABASE_PATH` settings in `config.py` and passing `config` into `build_repositories`). The unchanged API tests run against both backends and pass.
