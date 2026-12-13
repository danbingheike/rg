"""預約教室頁與 API（含用戶實際遇到的情況）。"""
import re
from datetime import date, timedelta

import reservations as rsv
from conftest import future
from views import week_start


def monday_of(iso):
    return week_start(iso).isoformat()


# ---- 頁面 ----

def test_rooms_page_lists_all_rooms(as_user):
    html = as_user().get("/rooms").get_data(as_text=True)
    for code in ("M101", "M102", "M201", "M202", "M301", "MB01"):
        assert code in html


def test_unknown_room_is_404(as_user):
    assert as_user().get("/rooms?room=999").status_code == 404


def test_garbage_week_falls_back(as_user):
    assert as_user().get("/rooms?week=abc").status_code == 200


def test_default_week_skips_past_week_on_sunday_night(as_user, monkeypatch):
    """用戶遇到的問題：週日晚上打開，整週都已過去拖不了 → 應直接顯示下週。"""
    monkeypatch.setattr(rsv, "first_bookable_day", lambda now=None: date(2026, 12, 14))
    html = as_user().get("/rooms").get_data(as_text=True)
    assert 'data-week="2026-12-14"' in html
    assert "2026/12/14" in html


def test_explicit_week_is_respected(as_user):
    html = as_user().get("/rooms?week=2026-12-09").get_data(as_text=True)
    assert 'data-week="2026-12-07"' in html


def test_week_page_has_next_week_link_for_hint(as_user):
    html = as_user().get("/rooms?room=2&week=2026-12-07").get_data(as_text=True)
    assert 'data-next-url="/rooms?room=2&amp;week=2026-12-14"' in html


def test_date_field_cannot_pick_past(as_user):
    html = as_user().get("/rooms").get_data(as_text=True)
    assert f'min="{date.today().isoformat()}"' in html


def test_room_count_updates_after_booking(as_user):
    """用戶遇到的問題：送出後左邊『本週 N 筆』沒變。重新載入該週要看到 +1。"""
    u = as_user()
    day = future(8)
    url = f"/rooms?room=2&week={day}"
    count = lambda: int(re.search(r"M102.*?本週 (\d+) 筆", u.get(url).get_data(as_text=True), re.S).group(1))
    before = count()
    assert u.book(day=day).status_code == 201
    assert count() == before + 1


# ---- 週格子 API ----

def test_week_api_shape(as_user):
    data = as_user().get("/api/rooms/1/week?start=2026-12-16").get_json()
    assert data["start"] == "2026-12-14"
    assert data["open"] == "08:00" and data["close"] == "22:00" and data["slot_minutes"] == 30


def test_week_api_unknown_room(as_user):
    assert as_user().get("/api/rooms/99/week").status_code == 404


def test_others_reservations_are_hidden_from_users(as_user):
    a, b = as_user("user1"), as_user("user2")
    day = future(6)
    assert a.book(day=day, purpose="秘密會議").status_code == 201
    mine = a.get(f"/api/rooms/2/week?start={day}").get_json()["reservations"]
    theirs = b.get(f"/api/rooms/2/week?start={day}").get_json()["reservations"]
    assert mine[0]["purpose"] == "秘密會議" and mine[0]["mine"] is True
    assert theirs[0]["purpose"] == "已被預約" and theirs[0]["mine"] is False
    assert theirs[0]["user"] is None


def test_admin_sees_purpose_and_name(as_user):
    as_user("user1").book(day=future(6), purpose="秘密會議")
    r = as_user("admin").get(f"/api/rooms/2/week?start={future(6)}").get_json()["reservations"][0]
    assert r["purpose"] == "秘密會議" and r["user"] == "王小明"


def test_rejected_reservation_not_drawn(as_user):
    # 範例資料：user3 在 M301（id 5）有一筆已退件
    day = future(3)
    data = as_user("admin").get(f"/api/rooms/5/week?start={day}").get_json()
    assert all(r["status"] != "rejected" for r in data["reservations"])


# ---- 物品剩餘 API ----

def test_availability(as_user):
    u = as_user()
    u.book(day=future(5), items={"3": 2})
    items = u.get(f"/api/availability?day={future(5)}&start=11:00&end=11:30").get_json()["items"]
    assert next(i for i in items if i["id"] == 3)["remaining"] == 1


def test_availability_bad_input(as_user):
    u = as_user()
    assert u.get("/api/availability?day=x&start=10:00&end=11:00").status_code == 400
    assert u.get(f"/api/availability?day={future(1)}&start=11:00&end=10:00").status_code == 400


# ---- 建立預約 API ----

def test_book_success_then_visible_in_week(as_user):
    u = as_user()
    r = u.book(day=future(5), items={"1": 1})
    assert r.status_code == 201
    new_id = r.get_json()["id"]
    week = u.get(f"/api/rooms/2/week?start={future(5)}").get_json()["reservations"]
    assert any(x["id"] == new_id and x["status"] == "pending" for x in week)


def test_book_next_week_from_button(as_user):
    """用戶遇到的問題：在本週頁面按『預約這間』訂到下週，送出後要能在下週看到。"""
    u = as_user()
    day = (date.today() + timedelta(days=7 - date.today().weekday())).isoformat()  # 下週一
    if day <= rsv.first_bookable_day().isoformat():
        day = future(8)
    r = u.book(day=day, start="09:00", end="10:00")
    assert r.status_code == 201
    week = u.get(f"/api/rooms/2/week?start={day}").get_json()
    assert week["start"] == monday_of(day)
    assert any(x["id"] == r.get_json()["id"] for x in week["reservations"])


def test_double_booking_rejected(as_user):
    assert as_user("user1").book().status_code == 201
    r = as_user("user2").book(start="11:00", end="13:00")
    assert r.status_code == 422
    assert "已經有人預約" in r.get_json()["errors"][0]


def test_api_csrf_error_is_json(as_user):
    u = as_user()
    r = u.client.post("/api/reservations", json={})
    assert r.status_code == 400 and "errors" in r.get_json()


def test_api_not_json(as_user):
    u = as_user()
    r = u.client.post("/api/reservations", data="x", headers={"X-CSRF-Token": u.token})
    assert r.status_code == 400


def test_api_errors_listed(as_user):
    r = as_user().book(purpose="", room_id=99)
    assert r.status_code == 422
    assert set(r.get_json()["errors"]) == {"請選擇教室", "請填寫用途"}


def test_admin_can_book_too(as_user):
    assert as_user("admin").book().status_code == 201


def test_init_db_command(app):
    result = app.test_cli_runner().invoke(args=["init-db"])
    assert "資料庫已重建" in result.output
