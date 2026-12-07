# Submission checklist (CSE 3102L Topic 04, OAuth 2.0 version)

## 1. Git repository with meaningful commits
```bash
cd enrollment-api-oauth2
git init -b main
git add .gitignore .env.example requirements*.txt requirements.lock pytest.ini
git commit -m "chore: project setup, pinned dependencies, env example"
git add app/errors.py app/config.py app/logging_config.py
git commit -m "feat: config from environment (secrets, OAuth clients), error types, logging"
git add app/domain app/repositories
git commit -m "feat: domain rules, OAuth entities, in-memory and SQLite repositories"
git add app/services/student_service.py app/services/course_service.py app/services/enrollment_service.py
git commit -m "feat: student, course and enrollment services"
git add app/security app/services/auth_service.py app/services/oauth_service.py
git commit -m "feat: OAuth 2.0 authorization server (grants, scopes, PKCE, refresh rotation) and bearer-token checks"
git add app/schemas.py app/routes app/templates app/middleware.py app/error_handlers.py run.py
git commit -m "feat: REST and OAuth endpoints protected by scopes and roles, sign-in page, RFC 9457 and RFC 6749 errors"
git add app/__init__.py
git commit -m "feat: wire services and register OAuth clients in create_app"
git add tests pytest.ini
git commit -m "test: integration, OAuth token and authorize flows, token attacks, authorization, storage tests"
git add postman
git commit -m "test: Postman collection and environment for the OAuth flows"
git add README.md docs SUBMISSION.md
git commit -m "docs: README, architecture note, submission checklist"
# create an empty repo on GitHub/GitLab, then:
git remote add origin <YOUR-REPO-URL>
git push -u origin main
```
Check: `git status` is clean and `.env`, `.venv`, `*.db` are NOT in `git ls-files`. Submit the repository URL.

## 2. README: framework and why, how to run, how to test
Done in `README.md`. Re-read it and make the "Why Flask?" sentence your own words.

## 3. Architecture note
Done in `docs/ARCHITECTURE.md` (file to layer table and the OAuth security flow).

## 4. Five or more automated tests including failure paths
`pytest` runs about 600 tests (every API test runs on both memory and SQLite). Failure paths covered: 401, 403, 404, 409, 413, 422, 500, and every OAuth error (invalid_client, invalid_grant, invalid_scope, invalid_request, unsupported_grant_type, unauthorized_client, access_denied).

## 4b. Postman
Collection and environment are in `postman/` (74 requests, 248 assertions). Import both, select the environment, run the collection. Run it once before the demo so you know it is green. Folder 4 shows the authorization code + PKCE flow end to end.

## 5. AI-use disclosure (replace the README section with true statements)
Draft, edit to match what you really did:
- AI (Claude) generated the first version of the project code, tests, Postman collection and documentation from the lab slides and my requests.
- I ran the project from a fresh clone, ran `pytest` (all passing) and ran the Postman collection (all green).
- I read every file and can explain it; I changed: <list your own changes>.
- I tried the OAuth flows by hand (password grant with curl, authorization code flow in Postman) and saw the 400, 401 and 403 responses.
- Things I verified against official sources: <RFC 6749 sections 4.1, 4.3, 4.4, 5.2; RFC 7636 (PKCE); RFC 6750 (bearer tokens); Flask docs; ...>.

## Final self-check from the slides
- [ ] Fresh clone runs using only the README
- [ ] `tests/test_services_without_http.py` shows `OAuthService` running without a server
- [ ] Storage can change by editing only `app/repositories/` (run `STORAGE=sqlite python run.py`; `tests/test_storage_backends.py` proves it)
- [ ] `test_unexpected_error_is_hidden_from_client_but_logged_in_full` shows the hidden error
- [ ] Postman collection runs green against your running server
- [ ] You can explain every line, including: what PKCE protects against, why refresh tokens rotate, why scope AND role are both checked
