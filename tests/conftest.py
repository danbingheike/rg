import os
import re
import sys
from datetime import date, timedelta

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app  # noqa: E402

PASSWORDS = {"admin": "admin123", "user1": "user123", "user2": "user123", "user3": "user123"}


@pytest.fixture
def app(tmp_path):
    return create_app({"TESTING": True, "DATABASE": str(tmp_path / "test.db")})


@pytest.fixture
def client(app):
    return app.test_client()


def csrf_of(client):
    with client.session_transaction() as s:
        return s.get("csrf")


def login(client, username, password=None):
    page = client.get("/login").get_data(as_text=True)
    token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    return client.post("/login", data={
        "username": username,
        "password": password if password is not None else PASSWORDS[username],
        "csrf_token": token,
    })


class Api:
    """登入後的使用者：帶好 CSRF 的 JSON 呼叫。"""

    def __init__(self, client):
        self.client = client
        client.get("/rooms")  # 產生 CSRF token
        self.token = csrf_of(client)

    def get(self, url):
        return self.client.get(url)

    def post(self, url, json=None):
        return self.client.post(url, json=json, headers={"X-CSRF-Token": self.token})

    def book(self, **kw):
        body = {"room_id": 2, "day": future(5), "start": "10:00", "end": "12:00",
                "purpose": "測試", "items": {}}
        body.update(kw)
        return self.post("/api/reservations", json=body)


@pytest.fixture
def as_user(app):
    def make(username="user1"):
        c = app.test_client()
        login(c, username)
        return Api(c)
    return make


def future(days):
    return (date.today() + timedelta(days=days)).isoformat()
