"""預約規則（reservations.py）：時間、重疊、物品數量。"""
from datetime import date, datetime, timedelta

import pytest

import reservations as rsv
from db import get_db

DAY = date(2030, 1, 7)          # 固定一個未來的星期一，測試不受今天影響
NOW = datetime(2030, 1, 6, 12)  # 前一天中午


def check(app, now=NOW, **kw):
    data = {"room_id": 2, "day": DAY.isoformat(), "start": "10:00", "end": "12:00",
            "purpose": "測試", "items": {}}
    data.update(kw)
    with app.app_context():
        return rsv.validate_new(get_db(), data, now=now)


def insert(app, status="pending", room_id=2, start="10:00", end="12:00", items=None, day=DAY):
    with app.app_context():
        db = get_db()
        cur = db.execute(
            "INSERT INTO reservations (user_id, room_id, day, start_time, end_time, purpose, status)"
            " VALUES (2, ?, ?, ?, ?, 'x', ?)", (room_id, day.isoformat(), start, end, status))
        for item_id, qty in (items or {}).items():
            db.execute("INSERT INTO reservation_items VALUES (?, ?, ?)", (cur.lastrowid, item_id, qty))
        db.commit()


# ---- 時間 ----

@pytest.mark.parametrize("value,ok", [
    ("08:00", True), ("21:30", True), ("10:30", True),
    ("10:15", False), ("8:00", False), ("24:00", False), ("", False), (None, False), ("ab:cd", False),
])
def test_valid_time(value, ok):
    assert rsv.valid_time(value) is ok


def test_time_slots_cover_opening_hours():
    slots = rsv.time_slots()
    assert slots[0] == "08:00" and slots[-1] == "22:00" and len(slots) == 29


@pytest.mark.parametrize("now,expected", [
    (datetime(2026, 12, 13, 9, 0), date(2026, 12, 13)),    # 早上 → 今天
    (datetime(2026, 12, 13, 21, 29), date(2026, 12, 13)),  # 最後一格前 → 今天
    (datetime(2026, 12, 13, 21, 30), date(2026, 12, 14)),  # 最後一格開始了 → 明天
    (datetime(2026, 12, 13, 22, 3), date(2026, 12, 14)),   # 用戶遇到的：週日晚上 10 點 → 下週一
])
def test_first_bookable_day(now, expected):
    assert rsv.first_bookable_day(now) == expected


def test_good_request_passes(app):
    clean, errors = check(app, items={"1": 1, "3": 2})
    assert errors == []
    assert clean["items"] == {1: 1, 3: 2}


@pytest.mark.parametrize("kw,message", [
    ({"start": "10:15"}, "30 分鐘"),
    ({"start": "12:00", "end": "10:00"}, "結束晚於開始"),
    ({"start": "10:00", "end": "10:00"}, "結束晚於開始"),
    ({"start": "07:30", "end": "09:00"}, "08:00～22:00"),
    ({"start": "21:00", "end": "22:30"}, "08:00～22:00"),
    ({"day": "2030-02-30"}, "日期格式"),
    ({"day": ""}, "日期格式"),
    ({"room_id": 99}, "請選擇教室"),
    ({"room_id": "abc"}, "請選擇教室"),
    ({"purpose": "   "}, "請填寫用途"),
    ({"purpose": "字" * 101}, "100 字"),
    ({"items": {"1": -1}}, "物品數量不正確"),
    ({"items": {"1": "兩個"}}, "物品數量不正確"),
    ({"items": {"99": 1}}, "找不到這項物品"),
])
def test_bad_requests_are_rejected(app, kw, message):
    clean, errors = check(app, **kw)
    assert clean is None
    assert any(message in e for e in errors), errors


def test_past_day_rejected(app):
    _, errors = check(app, now=datetime(2030, 1, 8, 9))
    assert "不能預約已經過去的時間" in errors


def test_today_earlier_time_rejected_later_time_ok(app):
    now = datetime(2030, 1, 7, 11, 0)
    assert check(app, now=now, start="10:30", end="12:00")[1] == ["不能預約已經過去的時間"]
    assert check(app, now=now, start="11:00", end="12:00")[1] == ["不能預約已經過去的時間"]
    assert check(app, now=now, start="11:30", end="12:00")[1] == []


def test_zero_quantity_items_are_ignored(app):
    clean, errors = check(app, items={"1": 0})
    assert errors == [] and clean["items"] == {}


# ---- 教室重疊 ----

@pytest.mark.parametrize("status", ["pending", "approved", "checked_out"])
def test_active_reservation_blocks_the_room(app, status):
    insert(app, status=status)
    _, errors = check(app, start="11:00", end="13:00")
    assert any("已經有人預約" in e for e in errors)


@pytest.mark.parametrize("status", ["rejected", "cancelled", "returned"])
def test_finished_reservation_frees_the_room(app, status):
    insert(app, status=status)
    assert check(app)[1] == []


@pytest.mark.parametrize("start,end", [("08:00", "10:00"), ("12:00", "13:00")])
def test_touching_slots_are_not_overlap(app, start, end):
    insert(app)
    assert check(app, start=start, end=end)[1] == []


def test_other_room_same_time_is_fine(app):
    insert(app, room_id=3)
    assert check(app)[1] == []


def test_other_day_same_time_is_fine(app):
    insert(app, day=DAY + timedelta(days=1))
    assert check(app)[1] == []


# ---- 物品數量（所有教室共用） ----

def test_items_are_shared_across_rooms(app):
    insert(app, room_id=3, items={3: 2})            # 筆電共 3 台，別間借走 2
    _, errors = check(app, items={"3": 2})
    assert any("筆電這個時段只剩 1 個" in e for e in errors)
    assert check(app, items={"3": 1})[1] == []


def test_items_free_again_outside_the_slot(app):
    insert(app, room_id=3, start="08:00", end="10:00", items={3: 3})
    assert check(app, items={"3": 3})[1] == []


def test_returned_items_are_available(app):
    insert(app, room_id=3, status="returned", items={3: 3})
    assert check(app, items={"3": 3})[1] == []


def test_available_items_report(app):
    insert(app, room_id=3, items={2: 4})
    with app.app_context():
        items = {i["name"]: i["remaining"] for i in
                 rsv.available_items(get_db(), DAY.isoformat(), "11:00", "11:30")}
    assert items["投影筆"] == 1 and items["筆電"] == 3


def test_create_saves_reservation_and_items(app):
    clean, _ = check(app, items={"1": 1, "2": 1})
    with app.app_context():
        db = get_db()
        new_id = rsv.create(db, 2, clean)
        row = db.execute("SELECT * FROM reservations WHERE id = ?", (new_id,)).fetchone()
        n = db.execute("SELECT COUNT(*) FROM reservation_items WHERE reservation_id = ?",
                       (new_id,)).fetchone()[0]
    assert row["status"] == "pending" and row["user_id"] == 2 and n == 2
