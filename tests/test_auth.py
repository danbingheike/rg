"""登入、登出、權限、CSRF。"""
from conftest import csrf_of, login


def test_login_page_opens(client):
    assert client.get("/login").status_code == 200


def test_anonymous_is_sent_to_login(client):
    r = client.get("/rooms")
    assert r.status_code == 302
    assert r.headers["Location"].startswith("/login?next=/rooms")


def test_anonymous_api_gets_401_json(client):
    r = client.get("/api/rooms/1/week")
    assert r.status_code == 401
    assert r.get_json()["error"] == "請先登入"


def test_wrong_password(client):
    r = login(client, "user1", "nope")
    assert r.status_code == 401
    assert "帳號或密碼錯誤" in r.get_data(as_text=True)


def test_unknown_user(client):
    assert login(client, "ghost", "x").status_code == 401


def test_user_lands_on_rooms_admin_on_board(app):
    u, a = app.test_client(), app.test_client()
    login(u, "user1")
    login(a, "admin")
    assert u.get("/").headers["Location"] == "/rooms"
    assert a.get("/").headers["Location"] == "/admin/board"


def test_login_without_csrf_is_rejected(client):
    r = client.post("/login", data={"username": "user1", "password": "user123"})
    assert r.status_code == 400


def test_next_param_cannot_leave_site(client):
    for evil in ("//evil.com", "/\\evil.com", "https://evil.com"):
        c = client.application.test_client()
        page = c.get("/login").get_data(as_text=True)
        import re
        token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
        r = c.post(f"/login?next={evil}", data={"username": "user1", "password": "user123",
                                                  "csrf_token": token})
        assert r.headers["Location"] == "/", evil


def test_next_param_inside_site_is_kept(client):
    client.get("/mine")
    import re
    page = client.get("/login?next=/mine").get_data(as_text=True)
    token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    r = client.post("/login?next=/mine", data={"username": "user1", "password": "user123",
                                               "csrf_token": token})
    assert r.headers["Location"] == "/mine"


def test_logout_needs_post_and_csrf(client):
    login(client, "user1")
    client.get("/rooms")
    assert client.get("/logout").status_code == 405
    assert client.post("/logout").status_code == 400
    r = client.post("/logout", data={"csrf_token": csrf_of(client)})
    assert r.headers["Location"] == "/login"
    assert client.get("/rooms").status_code == 302


def test_user_cannot_open_admin_board(as_user):
    assert as_user("user1").get("/admin/board").status_code == 403
    assert as_user("admin").get("/admin/board").status_code == 200


def test_admin_sidebar_shows_pending_count(as_user):
    html = as_user("admin").get("/admin/board").get_data(as_text=True)
    assert 'side-count">2' in html  # 範例資料有 2 筆待審核


def test_user_sidebar_has_no_admin_link(as_user):
    assert "借用看板" not in as_user("user1").get("/rooms").get_data(as_text=True)
