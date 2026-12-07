import pytest
from werkzeug.security import check_password_hash

from app.errors import ServiceUnavailable
from tests.conftest import assert_problem


@pytest.fixture
def email_capture(app, monkeypatch):
    sent = {"verification": {}, "reset": {}}
    sender = app.extensions["email_sender"]
    monkeypatch.setattr(
        sender,
        "send_verification_code",
        lambda email, code: sent["verification"].update(email=email, code=code),
    )
    monkeypatch.setattr(
        sender,
        "send_password_reset",
        lambda email, token: sent["reset"].update(email=email, token=token),
    )
    return sent


def register(client, password="correct-horse-battery"):
    return client.post(
        "/auth/register",
        json={"name": "Rahim", "email": "Rahim@Example.com", "password": password},
    )


def test_registration_sends_code_and_keeps_account_unverified(client, email_capture):
    response = register(client)
    assert response.status_code == 202
    assert email_capture["verification"]["email"] == "rahim@example.com"
    assert len(email_capture["verification"]["code"]) == 6
    assert "code" not in response.json
    assert client.get("/students").json == {"items": [], "count": 0}


def test_email_verification_requires_correct_code_and_enables_student(client, email_capture):
    register(client)
    code = email_capture["verification"]["code"]
    wrong_code = "000000" if code != "000000" else "000001"
    assert_problem(
        client.post(
            "/auth/verify-email",
            json={"email": "rahim@example.com", "code": wrong_code},
        ),
        401,
        "unauthorized",
    )

    response = client.post(
        "/auth/verify-email",
        json={
            "email": "rahim@example.com",
            "code": email_capture["verification"]["code"],
        },
    )
    assert response.status_code == 200
    assert client.get("/students").json["count"] == 1


def test_resend_verification_replaces_expired_or_invalidated_code(client, email_capture):
    register(client)
    original_code = email_capture["verification"]["code"]
    response = client.post(
        "/auth/resend-verification", json={"email": "rahim@example.com"}
    )
    assert response.status_code == 202
    replacement_code = email_capture["verification"]["code"]

    if replacement_code != original_code:
        assert_problem(
            client.post(
                "/auth/verify-email",
                json={"email": "rahim@example.com", "code": original_code},
            ),
            401,
            "unauthorized",
        )
    verified = client.post(
        "/auth/verify-email",
        json={"email": "rahim@example.com", "code": replacement_code},
    )
    assert verified.status_code == 200


def test_verification_code_is_limited_to_five_attempts(client, email_capture):
    register(client)
    code = email_capture["verification"]["code"]
    wrong_code = "000000" if code != "000000" else "000001"
    for _ in range(5):
        response = client.post(
            "/auth/verify-email",
            json={"email": "rahim@example.com", "code": wrong_code},
        )
    assert_problem(response, 401, "unauthorized")
    assert_problem(
        client.post(
            "/auth/verify-email",
            json={
                "email": "rahim@example.com",
                "code": email_capture["verification"]["code"],
            },
        ),
        401,
        "unauthorized",
    )


def test_forgot_and_reset_password_token_is_one_time(client, email_capture):
    register(client)
    client.post(
        "/auth/verify-email",
        json={
            "email": "rahim@example.com",
            "code": email_capture["verification"]["code"],
        },
    )
    forgotten = client.post(
        "/auth/forgot-password", json={"email": "rahim@example.com"}
    )
    assert forgotten.status_code == 202
    token = email_capture["reset"]["token"]
    student = client.application.extensions["student_service"].students.find_by_email(
        "rahim@example.com"
    )
    old_hash = student.password_hash

    reset = client.post(
        "/auth/reset-password",
        json={
            "email": "rahim@example.com",
            "token": token,
            "newPassword": "new-correct-password",
        },
    )
    assert reset.status_code == 200
    updated_student = client.application.extensions[
        "student_service"
    ].students.find_by_email("rahim@example.com")
    assert updated_student.password_hash != old_hash
    assert check_password_hash(updated_student.password_hash, "new-correct-password")
    assert_problem(
        client.post(
            "/auth/reset-password",
            json={
                "email": "rahim@example.com",
                "token": token,
                "newPassword": "another-correct-password",
            },
        ),
        401,
        "unauthorized",
    )


def test_forgot_password_does_not_disclose_unknown_account(client, email_capture):
    response = client.post(
        "/auth/forgot-password", json={"email": "unknown@example.com"}
    )
    assert response.status_code == 202
    assert "unknown@example.com" not in response.get_data(as_text=True)
    assert email_capture["reset"] == {}


def test_email_delivery_failure_does_not_leave_pending_account(client, app, monkeypatch):
    sender = app.extensions["email_sender"]

    def fail_sending(*_):
        raise ServiceUnavailable("Email delivery failed")

    monkeypatch.setattr(sender, "send_verification_code", fail_sending)
    assert_problem(register(client), 503, "service-unavailable")
    assert client.get("/students").json["count"] == 0


@pytest.mark.parametrize(
    "password",
    ["short", "p" * 129, 12345678, ""],
)
def test_registration_rejects_invalid_passwords(client, password):
    response = register(client, password=password)
    assert_problem(response, 422, "validation-failed")
