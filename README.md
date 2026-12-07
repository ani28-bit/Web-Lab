# Course Enrollment API (OAuth 2.0)

Small REST backend (Flask, Python 3.11+) for CSE 3102L Topic 04, protected with **OAuth 2.0**.
The API is its own authorization server and resource server. It has students, courses with limited seats, enrollments, user accounts, and roles.

This is the OAuth 2.0 version of the JWT project: the same resources and business rules, but sign-in now follows the OAuth standards (RFC 6749, 6750, 7009, 7636, 8414, 9068).

**Why Flask?** Small and readable, lets me wire the layers by hand so I can explain every line, and it matches the course starter project.

## Run
```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                 # Windows: copy .env.example .env   (required)
python run.py                        # http://127.0.0.1:5000
```
Generate your own secrets for `.env` (the example values are refused when `APP_ENV=production`):
```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

## Test
```bash
pytest            # about 600 tests, 7-8 seconds (API tests run on BOTH storage backends)
pytest -v         # list every test name
pytest tests/test_oauth_token.py -v       # password, client credentials, refresh, revoke
pytest tests/test_oauth_authorize.py -v   # authorization code + PKCE flow
pytest tests/test_access_tokens.py -v     # forged / expired / wrong-scope tokens
```
| File | What it checks |
|---|---|
| `test_students_api.py`, `test_courses_api.py`, `test_enrollments_api.py` | Every endpoint (as admin): success and failure cases, status codes, `Location`, error body, side effects on seats |
| `test_registration.py` | Sign-up rules, role cannot be chosen, duplicates, validation, no secrets in logs |
| `test_email_verification.py`, `test_password_reset.py`, `test_mail_backends.py` | Emailed 6-digit codes: sign-in blocked until verified, wrong/expired/reused codes, 5-guess lockout, resend cooldown, no account enumeration, reset signs out every device, SMTP sender with a fake server, old SQLite databases migrate |
| `test_oauth_token.py` | `/oauth/token` and `/oauth/revoke`: password, client_credentials and refresh_token grants, client authentication, scope rules, refresh rotation and reuse detection, standard error bodies |
| `test_oauth_authorize.py` | `/oauth/authorize`: full code + PKCE flow, single-use and expiring codes, wrong verifier, exact redirect_uri match, state, deny, wrong password, tampered form, clickjacking headers |
| `test_access_tokens.py` | Bearer-token checks: forged, expired, wrong issuer/audience/type, `alg: none`, missing claims, missing scope (403), app-only tokens |
| `test_authorization.py` | 401 for anonymous, 403 for the wrong role, object-level rules (a student sees only their own data) |
| `test_lifecycle.py`, `test_live_http.py` | A scripted end-to-end run; a real server over a real socket with a real OAuth token request |
| `test_platform.py` | Request IDs, access log, 404/405/413/500 in the standard error format |
| `test_services_without_http.py` | Domain rules, services, `OAuthService`, PKCE (RFC 7636 test vector), policies, with no web server |
| `test_storage_backends.py` | Memory and SQLite repositories obey the same contract (including OAuth tables); refresh tokens survive a restart on SQLite |
| `test_config.py` | Settings and fail-fast on bad values (secrets, redirect URIs, client ids) |

## How OAuth 2.0 works here

**Roles in OAuth**
- **Resource owner**: the user (student or admin).
- **Client**: the app that wants access. Two are pre-registered from `.env`: `enrollment-postman` (confidential, has a secret) and `enrollment-public` (public, no secret, PKCE only).
- **Authorization server**: `/oauth/authorize`, `/oauth/token`, `/oauth/revoke`.
- **Resource server**: the rest of the API. It accepts `Authorization: Bearer <access token>`.

**Endpoints**
| Endpoint | Purpose |
|---|---|
| `POST /auth/register` | Create a student account (OAuth does not define sign-up); emails a 6-digit code |
| `POST /auth/verify-email` | Enter the emailed code; the account can sign in only after this |
| `POST /auth/resend-verification` | Email a fresh verification code (always answers 202) |
| `POST /auth/forgot-password` | Email a password reset code (always answers 202) |
| `POST /auth/reset-password` | Set a new password with the emailed code; signs out every device |
| `GET /oauth/authorize` | Sign-in and consent page (browser) |
| `POST /oauth/authorize` | Submits the sign-in form; redirects to the client with a code |
| `POST /oauth/token` | Gives tokens for a grant (form-encoded, client authenticates with HTTP Basic) |
| `POST /oauth/revoke` | Revokes a refresh token (RFC 7009) |
| `GET /.well-known/oauth-authorization-server` | Discovery metadata (RFC 8414) |

**Grant types**
| Grant | Use it for | Notes |
|---|---|---|
| `authorization_code` + PKCE | Web, mobile and desktop apps (the recommended flow) | The app never sees the password. PKCE (S256) is required for every client. Codes live 60 s and work once. |
| `password` | Trusted first-party clients, testing | **Deprecated in OAuth 2.1**: the app sees the user's password. Only the confidential client may use it. |
| `client_credentials` | An app acting for itself (no user) | Confidential client only. Read-only `courses:read` scope. No refresh token. |
| `refresh_token` | Getting a new access token without signing in again | Rotates: each refresh token works once. Replaying an old one revokes the whole family. |

**Authorization code flow in one picture**
```
App                      Browser/User                API (authorization server)
 | 1. make code_verifier, code_challenge = SHA-256(verifier)
 |--- open /oauth/authorize?client_id&redirect_uri&scope&state&code_challenge --->|
 |                          |<------------- sign-in + consent page ---------------|
 |                          |--- email + password + Approve ---------------------->|
 |<-- 302 redirect_uri?code=...&state=... -----------------------------------------|
 | 2. POST /oauth/token  grant_type=authorization_code, code, redirect_uri, code_verifier
 |<-- access_token (JWT, 15 min) + refresh_token --------------------------------->|
 | 3. GET /courses   Authorization: Bearer <access_token>
```

**Tokens**
- **Access token**: a signed JWT (HS256, header `typ: at+jwt`). Claims: `iss`, `aud`, `sub`, `client_id`, `scope`, `iat`, `exp`, `jti`. Lives 15 minutes.
- **Refresh token**: a random opaque string (not a JWT). Only its SHA-256 hash is stored. Lives 7 days.
- **Authorization code**: random, hashed in storage, 60 seconds, single use, bound to client, redirect URI and PKCE challenge.

### Scopes and who may do what
A request is allowed only if **both** are true: the token has the **scope**, and the **user** has the right role or owns the record. A token never gets more scopes than the user's role allows, whatever the app asks for.

| Scope | Meaning | Student role | Admin role |
|---|---|---|---|
| `profile` | `GET /auth/me` | yes | yes |
| `courses:read` | `GET /courses...` | yes | yes |
| `courses:write` | create, change, delete courses | no | yes |
| `students:read` | `GET /students/{id}` (own only for students), `GET /students` (admin only) | yes | yes |
| `students:write` | create, change, delete students | no | yes |
| `enrollments:read` | list and read enrollments (own only for students) | yes | yes |
| `enrollments:write` | enroll and drop (only themselves for students) | yes | yes |
| `users:read` | `GET /users...` | no | yes |

`401` = no valid token (header `WWW-Authenticate: Bearer`, with `error="invalid_token"` when a bad token was sent). `403` = valid token, but missing scope (`error="insufficient_scope"` and the scope name in the header) or wrong role or someone else's data.

### Error formats
- API errors: RFC 9457 `application/problem+json` (`type`, `title`, `status`, `detail`, `requestId`).
- `/oauth/token` and `/oauth/revoke` errors: the standard OAuth body `{"error": "invalid_grant", "error_description": "...", "requestId": "..."}`, because OAuth clients and libraries expect exactly that. Status 400, or 401 with `WWW-Authenticate: Basic` for `invalid_client`.

## Email verification and password reset
Sign-up and password recovery both use a **6-digit code sent by email** (no links, so it works for any client).

```
POST /auth/register          {"name","email","password"}      -> 201, code emailed, emailVerified=false
POST /auth/verify-email      {"email","code"}                 -> 200, account can now sign in
POST /auth/resend-verification {"email"}                      -> 202 (same answer for any address)
POST /auth/forgot-password   {"email"}                        -> 202 (same answer for any address)
POST /auth/reset-password    {"email","code","newPassword"}   -> 200, every refresh token revoked
```
Rules: a code is random, expires after 10 minutes (`VERIFICATION_CODE_MINUTES`, `RESET_CODE_MINUTES`), works once, and is stored only as an HMAC. Five wrong guesses kill it. Asking again within 60 seconds (`CODE_RESEND_SECONDS`) sends nothing new. Every failure says the same thing (`400 invalid_code`). Until the email is verified, the password grant answers `invalid_grant` ("not verified") and the browser sign-in page shows a message instead of issuing a code. A successful reset also marks the email verified, because the code reached that inbox. The seeded admin is already verified.

**Where the email goes** (`MAIL_BACKEND`):
- `console` (default in development): the email is printed in the terminal running `python run.py`. Copy the code from there.
- `smtp`: real delivery. Set `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_SECURITY`, `MAIL_FROM`. Required when `APP_ENV=production`.
- `memory`: emails are kept in memory and listed at `GET /dev/outbox?to=<email>`. Used by the tests and by the Postman collection. That endpoint exists **only** with this backend, which production refuses.

```bash
# try it (console backend): register, read the code in the server terminal, verify, then sign in
curl -s -X POST localhost:5000/auth/register -H 'Content-Type: application/json' \
  -d '{"name":"Rahim","email":"rahim@example.com","password":"Passw0rdOK"}'
curl -s -X POST localhost:5000/auth/verify-email -H 'Content-Type: application/json' \
  -d '{"email":"rahim@example.com","code":"123456"}'
# forgot password
curl -s -X POST localhost:5000/auth/forgot-password -H 'Content-Type: application/json' -d '{"email":"rahim@example.com"}'
curl -s -X POST localhost:5000/auth/reset-password -H 'Content-Type: application/json' \
  -d '{"email":"rahim@example.com","code":"654321","newPassword":"NewPassw0rd9"}'
```
Existing SQLite databases are upgraded automatically at startup; accounts that existed before count as verified.

## Postman (with environment variables)
Files in `postman/`:
- `Enrollment API OAuth2.postman_collection.json`: 91 requests (folder 1 now verifies the email; folder 12 covers forgot/reset password)
- `Enrollment API OAuth2 - Local.postman_environment.json`

Steps:
1. Start the server **with the memory mail backend** so Postman can read the emailed codes: `MAIL_BACKEND=memory python run.py` (PowerShell: `$env:MAIL_BACKEND="memory"; python run.py`).
2. In Postman: **Import** both files, then choose the environment **Enrollment API OAuth2 - Local** (top-right dropdown).
3. The values `clientSecret`, `adminEmail` and `adminPassword` in the environment must match `.env` (they do by default).
4. Run the collection: **Run** and then **Run Enrollment API (OAuth 2.0)**. Everything should be green. Or send requests one by one from the top.

The collection drives even the browser part of the code flow with scripts (open the sign-in page, read the signed form token, submit the form with redirects switched off, read the code from the `Location` header, exchange it with the PKCE verifier), so it runs without a browser.

Environment variables:
| Variable | Meaning | Set by |
|---|---|---|
| `baseUrl` | `http://127.0.0.1:5000` | you |
| `clientId`, `clientSecret` | The confidential client (Basic auth on `/oauth/token`) | you |
| `publicClientId`, `redirectUri` | The public client and its registered redirect address | you |
| `adminEmail`, `adminPassword`, `studentName`, `studentPassword` | Test accounts | you |
| `studentEmail`, `otherEmail`, `courseCode` | Made unique on every run | pre-request scripts |
| `codeVerifier`, `codeChallenge`, `state` | PKCE values for the code flow | pre-request script (CryptoJS) |
| `requestToken`, `authCode` | Signed form token and the authorization code | test scripts |
| `adminToken`, `adminRefreshToken` | From 2.1 (password grant, admin) | test script |
| `studentToken`, `studentRefreshToken`, `oldRefreshToken` | From 2.2, replaced by 5.1 and 5.4 | test scripts |
| `narrowToken` | A `profile`-only token (2.3) | test script |
| `serviceToken` | App-only token (3.1) | test script |
| `codeFlowToken` | Token from the authorization code flow (4.3) | test script |
| `tamperedToken` | A student token with a damaged signature | pre-request script |
| `studentUserId`, `studentProfileId`, `otherStudentId`, `courseId`, `enrollmentId` | Ids from earlier requests | test scripts |

Requests use **Basic Auth** with `{{clientId}}` / `{{clientSecret}}` for the token endpoint, and **Bearer Token** with `{{adminToken}}`, `{{studentToken}}` and so on for the API. No token is pasted by hand.

Command line (Node.js needed, server running):
```bash
npx newman run "postman/Enrollment API OAuth2.postman_collection.json" -e "postman/Enrollment API OAuth2 - Local.postman_environment.json"
```
The email-verification and password-reset requests (1.1a-1.1e and folder 12) were added after the last full newman run; run the collection once and report any failure.

**Using Postman's own OAuth 2.0 helper (optional, not covered by the automated run).** In a request's **Authorization** tab choose **OAuth 2.0**, grant type **Authorization Code (With PKCE)**, Auth URL `{{baseUrl}}/oauth/authorize`, Access Token URL `{{baseUrl}}/oauth/token`, Client ID `{{publicClientId}}`, Callback URL `https://oauth.pstmn.io/v1/callback` (registered in `.env`), Scope `profile courses:read`, Client Authentication "Send client credentials in body", then **Get New Access Token**. Choose the *With PKCE* variant, because plain Authorization Code (no PKCE) is refused.

## Try it with curl
```bash
# 1. sign up, then get tokens with the password grant (confidential client)
curl -s -X POST localhost:5000/auth/register -H 'Content-Type: application/json' \
  -d '{"name":"Rahim","email":"rahim@example.com","password":"Passw0rdOK"}'
curl -s -X POST localhost:5000/oauth/token -u enrollment-postman:change-me-postman-client-secret \
  -d grant_type=password -d username=rahim@example.com -d password=Passw0rdOK
# 2. call the API with the access_token from step 1
curl -i localhost:5000/auth/me -H "Authorization: Bearer PASTE_ACCESS_TOKEN"        # 200
curl -i localhost:5000/auth/me                                                       # 401
curl -i localhost:5000/students -H "Authorization: Bearer PASTE_ACCESS_TOKEN"       # 403 (student)
# 3. an app acting for itself
curl -s -X POST localhost:5000/oauth/token -u enrollment-postman:change-me-postman-client-secret -d grant_type=client_credentials
# 4. refresh and revoke
curl -s -X POST localhost:5000/oauth/token -u enrollment-postman:change-me-postman-client-secret \
  -d grant_type=refresh_token -d refresh_token=PASTE_REFRESH_TOKEN
curl -i -X POST localhost:5000/oauth/revoke -u enrollment-postman:change-me-postman-client-secret -d token=PASTE_REFRESH_TOKEN
```
The authorization code flow needs a browser: open the Postman collection folder 4 for a scripted run.

## API
| Method and path | Needs scope | Also needs | Failures |
|---|---|---|---|
| `POST /auth/register` | public | | 422, 409 |
| `POST /auth/verify-email`, `POST /auth/reset-password` | public | emailed code | 422, 400 |
| `POST /auth/resend-verification`, `POST /auth/forgot-password` | public | | 422 |
| `GET /auth/me` | `profile` | | 401, 403 |
| `GET /users`, `GET /users/{id}` | `users:read` | admin | 401, 403, 404 |
| `POST /students` | `students:write` | admin | 401, 403, 422, 409 |
| `GET /students` | `students:read` | admin | 401, 403 |
| `GET /students/{id}` | `students:read` | admin, or own profile | 401, 403, 404 |
| `PUT/DELETE /students/{id}` | `students:write` | admin | 401, 403, 404, 409, 422 |
| `POST /courses` | `courses:write` | admin | 401, 403, 422, 409 |
| `GET /courses[?available=true]`, `GET /courses/{id}` | `courses:read` | (also open to app-only tokens) | 401, 403, 404 |
| `PUT/DELETE /courses/{id}` | `courses:write` | admin | 401, 403, 404, 409, 422 |
| `POST /enrollments` | `enrollments:write` | admin, or enrolling yourself | 401, 403, 422, 404, 409 |
| `GET /enrollments[?studentId=&courseId=]` | `enrollments:read` | students see only their own | 401, 403, 422 |
| `GET /enrollments/{id}` | `enrollments:read` | admin, or own | 401, 403, 404 |
| `DELETE /enrollments/{id}` | `enrollments:write` | admin, or own | 401, 403, 404 |
| `GET /health` | public | | |

Deleting a student profile also deletes its login account, so its tokens stop working and it cannot sign in or refresh.

## Storage: memory or SQLite
```bash
python run.py                          # STORAGE=memory (default): data and refresh tokens lost on restart
STORAGE=sqlite python run.py           # data saved in enrollment.db (set DATABASE_PATH to change)
# Windows PowerShell:  $env:STORAGE="sqlite"; python run.py
```
Services, domain, routes and schemas are identical for both. OAuth clients, codes and refresh tokens are stored too.

## Configuration
See `.env.example`: `APP_ENV`, `LOG_LEVEL`, `STORAGE`, `DATABASE_PATH`, `MAX_SEATS`, `MAX_BODY_BYTES`, `PORT`, `JWT_SECRET` (required, 32+ chars, signs access tokens and sign-in forms), `ACCESS_TOKEN_MINUTES`, `REFRESH_TOKEN_DAYS`, `OAUTH_CLIENT_ID`, `OAUTH_CLIENT_SECRET` (required), `OAUTH_PUBLIC_CLIENT_ID`, `OAUTH_REDIRECT_URIS`, `AUTH_CODE_SECONDS`, `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `PASSWORD_HASH_METHOD`, `MAIL_BACKEND`, `MAIL_FROM`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_SECURITY`, `VERIFICATION_CODE_MINUTES`, `RESET_CODE_MINUTES`, `CODE_RESEND_SECONDS`. Bad or missing values stop the app at startup. `.env` is git-ignored. Clients are re-registered from these settings at every startup.

## Dependencies
`requirements.txt` (direct, pinned: Flask, itsdangerous, PyJWT, python-dotenv), `requirements-dev.txt` (adds pytest), `requirements.lock` (full `pip freeze`). Audit with `pip install pip-audit && pip-audit -r requirements.txt`.

## Security choices
- Email codes: random (`secrets`), 6 digits, short-lived, single use, stored as HMAC-SHA256 keyed with `JWT_SECRET`, limited to 5 wrong guesses, never logged or returned by the API. Forgot/resend answer identically for unknown addresses. A password reset revokes all refresh tokens.
- PKCE (S256) required for every authorization code. Codes are single-use, short-lived, hashed, and tied to client, redirect URI and challenge.
- Redirect URIs must match a registered address **exactly**. A bad one shows an error page and is never redirected to (no open redirect).
- The sign-in form is a signed, time-limited token, so redirect URI and scope cannot be changed in the second step. The page cannot be framed (`X-Frame-Options`, CSP `frame-ancestors`), is never cached, and sends no referrer.
- Refresh tokens: opaque, hashed at rest, rotated on every use, family revoked if an old one is replayed, revocable, and invalid once the account is deleted.
- Client secrets and passwords are hashed. Same error for unknown user and wrong password, with similar timing. No secret, token, code, password or email is ever logged.
- Access tokens: fixed algorithm, required claims, issuer, audience and `typ` checked. The server also re-reads the user and caps scopes to the user's role on every request.
- Also: allow-listed input fields, size-limited bodies, sanitised request IDs, no stack traces to clients, `Cache-Control: no-store`, `nosniff`, debug mode off, example secrets refused in production.

## Limits (not implemented)
- **Access tokens cannot be revoked** before they expire (15 minutes). Revoking a refresh token stops new tokens. A fix is token introspection (RFC 7662) or a revoked-`jti` list.
- No dynamic client registration and no consent screen memory: clients come from `.env`, and the user signs in on every authorization.
- No rate limiting or lockout on `/oauth/token` and the sign-in form: add it for a real deployment. The email endpoints are limited per code (5 guesses, one email per minute per address and purpose) but not per IP.
- Emails are sent inside the request (a slow SMTP server slows the response); a real deployment would use a background queue. An unverified account is never deleted automatically.
- Registering an address that already has an account still answers `409`, which reveals that the address is registered (the forgot/resend endpoints do not).
- The `password` grant is deprecated; it is here for first-party testing. Remove `GRANT_PASSWORD` from the client in `create_app` to switch it off.
- Use HTTPS in real life: tokens, codes and passwords travel in requests. The API itself speaks plain HTTP.
- Symmetric signing (HS256): every service that verifies tokens needs the secret. Real multi-service systems use RS256/ES256 with a published key (JWKS).
- Memory storage resets on restart. SQLite uses one shared connection and each repository call commits alone, so a multi-step use case is not one transaction.
- Changing `ADMIN_PASSWORD` in `.env` does not change an admin that already exists in the database.

## AI-use disclosure (edit this honestly before submitting)
- What AI helped with: ...
- What I verified myself (ran the tests, ran the Postman collection, read each file, tried the flows): ...
