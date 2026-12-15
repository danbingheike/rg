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


# ---- 管理員操作（狀態轉換） ----

def act(app, rid, action, note="", now=NOW):
    with app.app_context():
        return rsv.transition(get_db(), rid, action, 1, note, now=now)


def status_of(app, rid):
    with app.app_context():
        return get_db().execute("SELECT * FROM reservations WHERE id = ?", (rid,)).fetchone()


def new_pending(app, **kw):
    insert(app, **kw)
    with app.app_context():
        return get_db().execute("SELECT MAX(id) FROM reservations").fetchone()[0]


ON_THE_DAY = datetime(2030, 1, 7, 9, 0)   # DAY 當天早上


def test_full_happy_path(app):
    rid = new_pending(app)
    assert act(app, rid, "approve", "OK") is None
    r = status_of(app, rid)
    assert r["status"] == "approved" and r["review_note"] == "OK" and r["reviewed_by"] == 1 and r["reviewed_at"]
    assert act(app, rid, "checkout", now=ON_THE_DAY) is None
    assert status_of(app, rid)["checked_out_at"].startswith("2030-01-07 09:00")
    assert act(app, rid, "return", now=datetime(2030, 1, 7, 12, 30)) is None
    r = status_of(app, rid)
    assert r["status"] == "returned" and r["returned_at"].startswith("2030-01-07 12:30")


@pytest.mark.parametrize("start_status,action", [
    ("pending", "checkout"), ("pending", "return"),
    ("approved", "approve"), ("approved", "reject"), ("approved", "return"),
    ("checked_out", "approve"), ("checked_out", "checkout"),
    ("returned", "return"), ("rejected", "approve"), ("cancelled", "approve"),
])
def test_cannot_skip_or_repeat_steps(app, start_status, action):
    rid = new_pending(app, status=start_status)
    code, message = act(app, rid, action, note="x", now=ON_THE_DAY)
    assert code == 409 and "目前是" in message
    assert status_of(app, rid)["status"] == start_status


def test_reject_needs_reason(app):
    rid = new_pending(app)
    assert act(app, rid, "reject", "  ") == (422, "退件請寫原因，申請人才知道怎麼調整")
    assert act(app, rid, "reject", "時段保留") is None
    assert status_of(app, rid)["review_note"] == "時段保留"


def test_note_length_limit(app):
    rid = new_pending(app)
    assert act(app, rid, "approve", "字" * 201)[0] == 422
    assert act(app, rid, "approve", "字" * 200) is None


def test_cannot_approve_or_checkout_after_slot(app):
    after = datetime(2030, 1, 7, 12, 0)   # DAY 12:00，預約 10:00–12:00 已結束
    rid = new_pending(app)
    assert "請改用退件" in act(app, rid, "approve", now=after)[1]
    assert act(app, rid, "reject", "過期", now=after) is None
    rid2 = new_pending(app, status="approved", room_id=3)
    assert act(app, rid2, "checkout", now=after)[0] == 422


def test_cannot_checkout_before_the_day(app):
    rid = new_pending(app, status="approved")
    assert act(app, rid, "checkout", now=NOW) == (422, "還沒到借用日期，當天再來領用")


def test_unknown_action_and_missing(app):
    rid = new_pending(app)
    assert act(app, rid, "explode")[0] == 404
    assert act(app, 9999, "approve")[0] == 404


# ---- 逾時未還：物品還沒回到架上，不能再借給別人 ----

LATE = datetime(2030, 1, 7, 10, 30)   # DAY 10:30，09:00–10:00 那筆已經逾時


def test_overdue_items_still_count_later_that_day(app):
    insert(app, status="checked_out", start="09:00", end="10:00", items={3: 3})
    _, errors = check(app, now=LATE, room_id=3, start="11:00", end="12:00", items={"3": 1})
    assert errors == ["筆電這個時段只剩 0 個"]


def test_overdue_items_still_count_next_day(app):
    insert(app, status="checked_out", start="09:00", end="10:00", items={3: 2})
    tomorrow = (DAY + timedelta(days=1)).isoformat()
    _, errors = check(app, now=LATE, day=tomorrow, items={"3": 2})
    assert errors == ["筆電這個時段只剩 1 個"]


def test_checked_out_on_time_only_holds_its_own_slot(app):
    # 還在借用時段內、沒逾時：照常只佔自己的時段
    insert(app, status="checked_out", start="09:00", end="12:00", items={3: 3})
    assert check(app, now=datetime(2030, 1, 7, 9, 30), room_id=3,
                 start="13:00", end="14:00", items={"3": 3})[1] == []


def test_checkout_refused_until_overdue_items_are_back(app):
    late = new_pending(app, status="checked_out", start="09:00", end="10:00", items={3: 3})
    rid = new_pending(app, status="approved", room_id=3, start="11:00", end="12:00", items={3: 1})
    assert act(app, rid, "checkout", now=datetime(2030, 1, 7, 11, 0)) == (
        422, "筆電架上只剩 0 個（有借用還沒歸還），先等歸還再借出")
    assert status_of(app, rid)["status"] == "approved"
    assert act(app, late, "return", now=datetime(2030, 1, 7, 11, 5)) is None
    assert act(app, rid, "checkout", now=datetime(2030, 1, 7, 11, 10)) is None


def test_flags(app):
    def flags(status, day, end="12:00", now=datetime(2030, 1, 7, 13, 0)):
        card = {"status": status, "day": day, "end_time": end}
        return [f for f, _ in rsv.add_flags([card], now)[0]["flags"]]
    assert flags("pending", "2030-01-07") == ["今天", "已過時段"]
    assert flags("approved", "2030-01-06") == ["未領用"]
    assert flags("checked_out", "2030-01-07") == ["今天", "逾時未還"]
    assert flags("checked_out", "2030-01-07", end="15:00") == ["今天"]
    assert flags("returned", "2030-01-06") == []


def test_fixed_now_setting(tmp_path):
    from app import create_app
    fixed = datetime(2031, 5, 5, 9, 0)
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "f.db"), "FIXED_NOW": fixed})
    with app.app_context():
        assert rsv.current_time() == fixed
    assert rsv.current_time() != fixed   # 不在 app 裡就用真的時間


# ---- 已核准沒來領：時段過了由管理員結案 ----

AFTER = datetime(2030, 1, 7, 12, 30)   # DAY 12:30，10:00–12:00 已結束


def test_noshow_closes_approved_after_slot(app):
    rid = new_pending(app, status="approved", items={3: 1})
    assert act(app, rid, "noshow", now=AFTER) is None
    r = status_of(app, rid)
    assert r["status"] == "no_show" and r["closed_by"] == 1 and r["closed_at"].startswith("2030-01-07 12:30")


def test_noshow_not_allowed_before_slot_ends(app):
    rid = new_pending(app, status="approved")
    assert act(app, rid, "noshow", now=datetime(2030, 1, 7, 11, 0)) == (
        422, "時段還沒結束，不能標記未領用")
    assert status_of(app, rid)["status"] == "approved"


@pytest.mark.parametrize("status", ["pending", "checked_out", "returned", "cancelled"])
def test_noshow_only_from_approved(app, status):
    rid = new_pending(app, status=status)
    assert act(app, rid, "noshow", now=AFTER)[0] == 409


def test_noshow_is_an_ended_status(app):
    assert "no_show" in rsv.ENDED and rsv.STATUS_LABELS["no_show"] == "未領用"
    rid = new_pending(app, status="no_show")
    r = status_of(app, rid)
    assert [s[0] for s in rsv.steps(dict(r))] == ["申請", "核准", "未領用"]


# ---- 申請人取消：待審核隨時可以；已核准要在時段開始前 ----

def cancel(app, rid, user_id=2, now=NOW):
    with app.app_context():
        return rsv.cancel(get_db(), rid, user_id, now=now)


def test_cancel_approved_before_start(app):
    rid = new_pending(app, status="approved", items={3: 3})
    assert cancel(app, rid) is True
    r = status_of(app, rid)
    assert r["status"] == "cancelled" and r["closed_by"] == 2 and r["closed_at"]
    # 物品與時段釋出
    assert check(app, room_id=2, items={"3": 3})[1] == []


def test_cannot_cancel_approved_once_started(app):
    rid = new_pending(app, status="approved")
    assert cancel(app, rid, now=datetime(2030, 1, 7, 10, 0)) is False
    assert status_of(app, rid)["status"] == "approved"


@pytest.mark.parametrize("status", ["checked_out", "returned", "rejected", "no_show"])
def test_cannot_cancel_after_checkout_or_ended(app, status):
    assert cancel(app, new_pending(app, status=status)) is False


def test_cannot_cancel_someone_else(app):
    assert cancel(app, new_pending(app, status="approved"), user_id=3) is False


def test_cancelled_after_approval_keeps_approval_step(app):
    rid = new_pending(app, status="approved")
    with app.app_context():
        get_db().execute("UPDATE reservations SET reviewed_at = '2030-01-06 09:00:00' WHERE id = ?", (rid,))
        get_db().commit()
    cancel(app, rid)
    assert [s[0] for s in rsv.steps(dict(status_of(app, rid)))] == ["申請", "核准", "已取消"]


# ---- 借出、歸還要記是誰處理的 ----

def test_checkout_and_return_record_who(app):
    rid = new_pending(app, status="approved")
    with app.app_context():
        db = get_db()
        assert rsv.transition(db, rid, "checkout", 1, now=ON_THE_DAY) is None
        assert rsv.transition(db, rid, "return", 1, now=AFTER) is None
        card = rsv.fetch_cards(db, "r.id = ?", (rid,))[0]
    r = status_of(app, rid)
    assert r["checked_out_by"] == 1 and r["returned_by"] == 1
    assert card["checkout_name"] == "管理員" and card["return_name"] == "管理員"
