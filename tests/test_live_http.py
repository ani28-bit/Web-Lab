"""Real HTTP over a real socket: starts the server on a free port and talks to
it with urllib, like Postman or curl would. Slowest test, so just one flow."""
import json
import threading
import urllib.error
import urllib.request

import pytest
from werkzeug.serving import make_server

from app import create_app
import base64
import urllib.parse

from tests.conftest import ADMIN_EMAIL, ADMIN_PASSWORD, CLIENT_ID, CLIENT_SECRET, base_settings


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

    # OAuth token request: form-encoded body + HTTP Basic client authentication
    form = urllib.parse.urlencode({"grant_type": "password", "username": ADMIN_EMAIL,
                                   "password": ADMIN_PASSWORD}).encode()
    basic = base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
    req = urllib.request.Request(f"{base_url}/oauth/token", data=form, method="POST", headers={
        "Content-Type": "application/x-www-form-urlencoded", "Authorization": f"Basic {basic}"})
    with urllib.request.urlopen(req, timeout=5) as resp:
        assert resp.status == 200
        login = json.loads(resp.read())
    assert login["token_type"] == "Bearer"
    admin = login["access_token"]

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
