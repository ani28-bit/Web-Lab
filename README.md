# Course Enrollment API (with JWT authentication)

Small REST backend (Flask, Python 3.11+) for CSE 3102L Topic 04.
Domain: **students**, **courses with limited seats**, **enrollments**, plus **user accounts with JWT login and role-based authorization**.

Failing business rules (409): *no seats left*, *already enrolled*, *cannot shrink seats below enrolled*, *cannot delete a student/course that still has enrollments*.

**Why Flask?** Small and readable, lets me wire the layers by hand so I can explain every line, and it matches the course starter project.

## Run
```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                 # required: it holds JWT_SECRET and the first admin account
python run.py                        # http://127.0.0.1:5000
```
Generate your own secret for `.env` (the example value is only for local use and is refused when `APP_ENV=production`):
```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

## Test
```bash
pytest            # about 380 tests, 4-5 seconds (API tests run on BOTH storage backends)
pytest -v         # list every test name
```
| File | What it checks |
|---|---|
| `test_students_api.py`, `test_courses_api.py`, `test_enrollments_api.py` | Integration tests for every endpoint (as admin): success and failure cases, status codes, `Location`, error body, side effects on seats |
| `test_auth_api.py` | Register, login, refresh, `/auth/me`; forged, expired, wrong-type, `alg: none`, tampered and incomplete tokens; no user enumeration; no secrets in logs |
| `test_authorization.py` | 401 for anonymous, 403 for the wrong role, object-level rules (a student sees and changes only their own data) |
| `test_lifecycle.py` | One scripted create, read, update, enroll, fail, drop, delete run |
| `test_live_http.py` | Starts a real server and calls it over HTTP, with a real login |
| `test_platform.py` | Request IDs, access log, no personal data in logs, 404/405/413/500 in the same error format |
| `test_services_without_http.py` | Domain rules, services (including `AuthService`) and policies with no web server |
| `test_storage_backends.py` | Memory and SQLite repositories obey the same contract; restart persistence; DB constraints |
| `test_config.py` | Settings and fail-fast on bad values (including a missing or weak `JWT_SECRET`) |

## Authentication and authorization

### How it works
1. `POST /auth/register` creates a **student** account and a linked student profile. A `role` sent by the client is ignored.
2. `POST /auth/login` checks the password (hashed with scrypt) and returns an **access token** (JWT, 15 minutes) and a **refresh token** (JWT, 7 days).
3. Every protected request sends `Authorization: Bearer <accessToken>`.
4. `POST /auth/refresh` exchanges a refresh token for a new access token.

Tokens are HS256 JWTs signed with `JWT_SECRET`. Claims: `iss`, `sub` (user id), `type` (`access` or `refresh`), `role`, `iat`, `exp`, `jti`. The server accepts only HS256, requires all claims, checks the issuer, and rejects a refresh token used as an access token (and the reverse). On each request it loads the user from storage, so the role in the database decides, and a deleted account's tokens stop working.

The first **admin** is created at startup from `ADMIN_EMAIL` and `ADMIN_PASSWORD` (if it does not exist yet). Nobody can become admin through the API.

### Who may do what
| Endpoint | Anonymous | Student | Admin |
|---|---|---|---|
| `GET /health`, `POST /auth/register`, `/auth/login`, `/auth/refresh` | yes | yes | yes |
| `GET /auth/me` | 401 | yes | yes |
| `GET /courses`, `GET /courses/{id}` | 401 | yes | yes |
| `POST/PUT/DELETE /courses...` | 401 | 403 | yes |
| `GET /students/{id}` | 401 | own profile only (else 403) | yes |
| `GET/POST /students`, `PUT/DELETE /students/{id}` | 401 | 403 | yes |
| `GET /users`, `GET /users/{id}` | 401 | 403 | yes |
| `POST /enrollments` | 401 | only for themselves (else 403) | any student |
| `GET /enrollments` | 401 | only their own (listing someone else's: 403) | all |
| `GET/DELETE /enrollments/{id}` | 401 | only their own (else 403) | yes |

Deleting a student profile also deletes its login account.

### Error responses
`401` = no valid token (`WWW-Authenticate: Bearer`), `403` = logged in but not allowed. Both use the same RFC 9457 `application/problem+json` format as every other error. Login failures give the same message for an unknown email and a wrong password.

## Postman (with environment variables)
Files in `postman/`:
- `Enrollment API.postman_collection.json`: 47 requests with test scripts
- `Enrollment API - Local.postman_environment.json`: the environment

Steps:
1. Start the server (`python run.py`) with the admin credentials from `.env.example`.
2. In Postman: **Import** both files, then choose the environment **Enrollment API - Local** (top-right dropdown).
3. Run the collection in order: **Runner**, select the collection, **Run**. Or send the requests one by one from the top.

Environment variables:
| Variable | Meaning | Set by |
|---|---|---|
| `baseUrl` | Server address, `http://127.0.0.1:5000` | you |
| `adminEmail`, `adminPassword` | Must match `ADMIN_EMAIL` / `ADMIN_PASSWORD` in `.env` | you |
| `studentName`, `studentPassword` | Details for the test student | you |
| `studentEmail`, `otherEmail`, `courseCode` | Made unique on every run | pre-request scripts |
| `adminToken`, `adminRefreshToken` | From **1.4 Login - admin** | test script |
| `studentToken`, `studentRefreshToken` | From **1.5 Login - student**; `studentToken` is replaced by **1.12 Refresh** | test script |
| `tamperedToken` | A student token with a damaged signature | pre-request script |
| `studentUserId`, `studentProfileId`, `otherStudentId`, `courseId`, `enrollmentId` | Ids returned by earlier requests | test scripts |

Requests use `Bearer {{adminToken}}` or `Bearer {{studentToken}}` in the **Authorization** tab, so no token is ever pasted by hand. Each request has `pm.test` assertions (status, problem format, role rules). The run creates its own data and deletes it at the end, so it can be repeated.

The same collection from the command line (Node.js needed):
```bash
npx newman run "postman/Enrollment API.postman_collection.json" -e "postman/Enrollment API - Local.postman_environment.json"
```
Last verified run: 47 requests, 144 assertions, 0 failures, on both memory and SQLite storage, run twice in a row.

## API
| Method and path | Success | Failures |
|---|---|---|
| `POST /auth/register` `{name,email,password}` | 201 + `Location` | 422, 409 |
| `POST /auth/login` `{email,password}` | 200 tokens | 422, 401 |
| `POST /auth/refresh` `{refreshToken}` | 200 | 422, 401 |
| `GET /auth/me` | 200 | 401 |
| `GET /users`, `GET /users/{id}` | 200 | 401, 403, 404 |
| `POST /students` `{name,email}` | 201 + `Location` | 401, 403, 422, 409 |
| `GET /students`, `GET /students/{id}` | 200 | 401, 403, 404 |
| `PUT /students/{id}` | 200 | 401, 403, 422, 404, 409 |
| `DELETE /students/{id}` | 204 | 401, 403, 404, 409 |
| `POST /courses` `{code,title,seats}` | 201 + `Location` | 401, 403, 422, 409 |
| `GET /courses[?available=true]`, `GET /courses/{id}` | 200 | 401, 404 |
| `PUT /courses/{id}` | 200 | 401, 403, 422, 404, 409 |
| `DELETE /courses/{id}` | 204 | 401, 403, 404, 409 |
| `POST /enrollments` `{studentId,courseId}` | 201 + `Location` | 401, 403, 422, 404, 409 |
| `GET /enrollments[?studentId=&courseId=]`, `GET /enrollments/{id}` | 200 | 401, 403, 422, 404 |
| `DELETE /enrollments/{id}` (drop, frees the seat) | 204 | 401, 403, 404 |
| `GET /health` | 200 | |

Error example:
```json
{"type": "/problems/forbidden", "title": "Forbidden", "status": 403,
 "detail": "You do not have permission to perform this action", "requestId": "c631fdb3d304"}
```
Validation errors add `"errors": [{"field": "password", "message": "must be at least 8 characters"}]`.

## Try it by hand (curl)
```bash
curl -s -X POST localhost:5000/auth/register -H 'Content-Type: application/json' \
  -d '{"name":"Rahim","email":"rahim@example.com","password":"Passw0rdOK"}'
TOKEN=$(curl -s -X POST localhost:5000/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"rahim@example.com","password":"Passw0rdOK"}' | python -c "import sys,json; print(json.load(sys.stdin)['accessToken'])")
curl -i localhost:5000/auth/me -H "Authorization: Bearer $TOKEN"     # 200
curl -i localhost:5000/auth/me                                        # 401
curl -i localhost:5000/students -H "Authorization: Bearer $TOKEN"    # 403 (student, not admin)
```

## Storage: memory or SQLite
```bash
python run.py                          # STORAGE=memory (default), data lost on restart
STORAGE=sqlite python run.py           # data saved in enrollment.db (set DATABASE_PATH to change)
# Windows PowerShell:  $env:STORAGE="sqlite"; python run.py
```
Services, domain, routes and schemas are identical for both. The API tests run once per backend.

## Configuration
Environment variables (see `.env.example`): `APP_ENV`, `LOG_LEVEL`, `STORAGE`, `DATABASE_PATH`, `MAX_SEATS`, `MAX_BODY_BYTES`, `PORT`, `JWT_SECRET` (required, 32+ chars), `ACCESS_TOKEN_MINUTES`, `REFRESH_TOKEN_DAYS`, `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `PASSWORD_HASH_METHOD` (tests use a fast one). Invalid or missing values stop the app at startup. `.env` is git-ignored.

## Dependencies
`requirements.txt` (direct, pinned: Flask, PyJWT, python-dotenv), `requirements-dev.txt` (adds pytest), `requirements.lock` (full `pip freeze`). Audit with `pip install pip-audit && pip-audit -r requirements.txt`.

## Security choices
- Passwords: 8-128 characters with a letter and a digit, hashed (scrypt), never logged or returned.
- Login: same error for unknown email and wrong password, and a dummy hash check so timing is similar.
- Tokens: short-lived access token, fixed algorithm list, required claims, token type checked, secret from the environment and refused if missing, short or still the example value in production.
- Authorization: checked on the server for every request; students can only touch their own records; roles cannot be set through the API.
- Also: allow-listed input fields (no mass assignment), size-limited bodies, sanitised request IDs, no personal data or tokens in logs, no stack traces to clients, `Cache-Control: no-store`, `nosniff`, debug mode off.

## Limits (not implemented)
- No logout or token revocation: a stolen refresh token works until it expires or the account is deleted. A fix is a server-side list of revoked token ids (`jti`).
- No login rate limiting or account lockout: add one in front of `/auth/login` for a real deployment.
- Run behind HTTPS in real use; tokens in plain HTTP can be stolen.
- Registering reveals whether an email is taken (409), a common trade-off.
- Memory storage resets on restart. SQLite uses one shared connection and each repository call commits on its own, so a multi-step use case is not one transaction.
- Changing `ADMIN_PASSWORD` in `.env` does not change an admin that already exists in the database.

## AI-use disclosure (edit this honestly before submitting)
- What AI helped with: ...
- What I verified myself (ran the tests, ran the Postman collection, read each file): ...
