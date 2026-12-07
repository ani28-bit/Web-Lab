"""Account registration (OAuth does not define it; tokens come from /oauth/token)."""
import logging

import pytest

from tests.conftest import ADMIN_EMAIL, assert_problem


def test_register_creates_a_student_account(register, client):
    r = register()
    assert r.status_code == 201
    assert r.headers["Location"] == f"/users/{r.json['id']}"
    assert r.json["email"] == "salma@example.com"
    assert r.json["role"] == "student"
    assert r.json["studentId"] is not None
    assert "password" not in r.json and "passwordHash" not in r.json and "password_hash" not in r.json
    profile = client.get(f"/students/{r.json['studentId']}")  # a linked student profile exists
    assert profile.status_code == 200 and profile.json["email"] == "salma@example.com"


def test_role_field_in_the_request_is_ignored(anon):
    r = anon.post("/auth/register", json={"name": "Evil", "email": "evil@example.com",
                                          "password": "Passw0rdOK", "role": "admin"})
    assert r.status_code == 201 and r.json["role"] == "student"


def test_email_is_normalised_and_duplicates_conflict(register):
    assert register(email="  Salma@Example.COM ").json["email"] == "salma@example.com"
    assert_problem(register(email="salma@example.com"), 409, "conflict")


def test_register_conflicts_with_existing_student_profile_and_admin(client, register):
    client.post("/students", json={"name": "Imported", "email": "imported@example.com"})
    assert_problem(register(email="imported@example.com"), 409, "conflict")
    assert_problem(register(email=ADMIN_EMAIL), 409, "conflict")


@pytest.mark.parametrize("payload, bad_field", [
    ({"name": "A", "email": "a@b.co", "password": "short1"}, "password"),
    ({"name": "A", "email": "a@b.co", "password": "onlyletters"}, "password"),
    ({"name": "A", "email": "a@b.co", "password": "12345678"}, "password"),
    ({"name": "A", "email": "a@b.co", "password": "a1" * 65}, "password"),
    ({"name": "A", "email": "a@b.co", "password": 12345678}, "password"),
    ({"name": "A", "email": "a@b.co"}, "password"),
    ({"name": "A", "email": "bad", "password": "Passw0rdOK"}, "email"),
    ({"name": "", "email": "a@b.co", "password": "Passw0rdOK"}, "name"),
])
def test_register_validation(anon, payload, bad_field):
    body = assert_problem(anon.post("/auth/register", json=payload), 422, "validation-failed")
    assert bad_field in {e["field"] for e in body["errors"]}


def test_old_json_login_endpoints_are_gone(anon):
    assert anon.post("/auth/login", json={"email": "a@b.co", "password": "x"}).status_code == 404
    assert anon.post("/auth/refresh", json={}).status_code == 404


def test_registration_logs_contain_no_password_or_email(register, caplog):
    caplog.set_level(logging.DEBUG, logger="app")
    register(email="private.person@example.com", password="Sup3rSecretPw")
    text = "\n".join(caplog.messages)
    assert "Sup3rSecretPw" not in text and "private.person@example.com" not in text
