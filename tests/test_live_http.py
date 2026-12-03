"""Real HTTP over a real socket: starts the server on a free port and talks to
it with urllib, like Postman or curl would. Slowest test, so just one flow."""
import json
import threading
import urllib.error
import urllib.request

import pytest
from werkzeug.serving import make_server

from app import create_app
from tests.conftest import ADMIN_EMAIL, ADMIN_PASSWORD, base_settings


@pytest.fixture
def base_url():
    app = create_app(base_settings())
    server = make_server("127.0.0.1", 0, app)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    thread.join(timeout=5)


def call(method, url, body=None, token=None):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            raw = resp.read()
            return resp.status, dict(resp.headers), (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), json.loads(e.read())


def test_enrollment_flow_over_real_http(base_url):
    # no token: refused
    assert call("GET", f"{base_url}/courses")[0] == 401

    status, _, login = call("POST", f"{base_url}/auth/login",
                            {"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert status == 200
    admin = login["accessToken"]

    status, _, student = call("POST", f"{base_url}/students", {"name": "Rahim", "email": "r@b.co"}, admin)
    assert status == 201
    status, _, course = call("POST", f"{base_url}/courses",
                             {"code": "CSE3102L", "title": "Web Lab", "seats": 1}, admin)
    assert status == 201

    body = {"studentId": student["id"], "courseId": course["id"]}
    status, headers, enrollment = call("POST", f"{base_url}/enrollments", body, admin)
    assert status == 201 and headers["Location"] == f"/enrollments/{enrollment['id']}"

    status, headers, problem = call("POST", f"{base_url}/enrollments", body, admin)
    assert status == 409
    assert headers["Content-Type"].startswith("application/problem+json")

    assert call("DELETE", f"{base_url}/enrollments/{enrollment['id']}", token=admin)[0] == 204
    assert call("GET", f"{base_url}/courses/{course['id']}", token=admin)[2]["availableSeats"] == 1
