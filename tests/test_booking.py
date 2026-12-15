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


# ---- 我的借用、取消 ----

def test_mine_lists_only_own_reservations(as_user):
    html = as_user("user2").get("/mine").get_data(as_text=True)
    assert "社團幹部會議" in html and "期末報告排練" in html   # user2 的
    assert "系學會說明會" not in html                           # user3 的


def test_mine_done_tab_shows_rejection_note(as_user):
    html = as_user("user3").get("/mine?show=done").get_data(as_text=True)
    assert "小組面試" in html and "該時段會議室已保留給系務會議" in html


def test_mine_progress_steps(as_user):
    html = as_user("user2").get("/mine").get_data(as_text=True)
    assert html.count('class="is-done"') >= 3      # 借出中那筆：申請、核准、領用
    assert "取消預約" in html                        # 待審核那筆可以取消


def test_mine_bad_filter_falls_back(as_user):
    assert as_user().get("/mine?show=xxx").status_code == 200


def test_cancel_own_pending(as_user):
    u = as_user("user1")
    new_id = u.book(day=future(6)).get_json()["id"]
    r = u.client.post(f"/mine/{new_id}/cancel", data={"csrf_token": u.token})
    assert r.headers["Location"] == "/mine"
    assert "已取消這筆預約" in u.get("/mine").get_data(as_text=True)
    # 時段釋出：別人可以約同一段
    assert as_user("user2").book(day=future(6)).status_code == 201


def test_cannot_cancel_others_or_ended(as_user):
    u = as_user("user1")
    # 4 號是 user3 的待審核；1 號是 user1 自己但已歸還
    for rid in (4, 1, 999):
        u.client.post(f"/mine/{rid}/cancel", data={"csrf_token": u.token})
        assert "只能取消自己待審核、或已核准但還沒開始的預約" in u.get("/mine").get_data(as_text=True)
    week = as_user("admin").get(f"/api/rooms/1/week?start={future(1)}").get_json()["reservations"]
    assert any(x["id"] == 4 and x["status"] == "pending" for x in week)


def test_cancel_needs_csrf(as_user):
    u = as_user("user1")
    new_id = u.book(day=future(6)).get_json()["id"]
    assert u.client.post(f"/mine/{new_id}/cancel").status_code == 400


def test_purpose_is_escaped_on_mine(as_user):
    u = as_user("user1")
    u.book(day=future(6), purpose="');alert(1);//<b>x</b>")
    html = u.get("/mine").get_data(as_text=True)
    assert "<b>x</b>" not in html
    assert "alert(1)" not in html.split("onsubmit=")[1].split(">")[0]


# ---- 管理員看板與 API ----

def test_board_columns(as_user):
    html = as_user("admin").get("/admin/board").get_data(as_text=True)
    for title in ("待審核", "待領用", "借出中", "已結束"):
        assert title in html
    assert html.count('class="bcard"') == 6   # 範例資料 6 筆


def test_board_action_api(as_user):
    a = as_user("admin")
    r = a.post("/api/admin/reservations/4/approve", json={"note": "可以"})
    body = r.get_json()
    assert r.status_code == 200 and body["column"] == "approved" and body["pending_count"] == 1
    assert 'data-status="approved"' in body["html"] and "可以" in body["html"]
    assert body["message"] == "已核准：系學會說明會"


def test_board_api_conflict_and_validation(as_user):
    a = as_user("admin")
    assert a.post("/api/admin/reservations/3/approve").status_code == 409     # 已核准
    assert a.post("/api/admin/reservations/4/reject", json={"note": ""}).status_code == 422
    assert a.post("/api/admin/reservations/4/fly").status_code == 404
    assert a.post("/api/admin/reservations/999/approve").status_code == 404


def test_board_api_forbidden_for_users(as_user):
    r = as_user("user1").post("/api/admin/reservations/4/approve")
    assert r.status_code == 403 and r.get_json()["errors"] == ["只有管理員可以使用這個功能"]


def test_board_api_needs_csrf(as_user):
    a = as_user("admin")
    assert a.client.post("/api/admin/reservations/4/approve", json={}).status_code == 400


def test_board_html_is_escaped(as_user):
    as_user("user1").book(day=future(6), purpose="<script>alert(1)</script>")
    html = as_user("admin").get("/admin/board").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html


# ---- 看板搜尋、看全部 ----

def board_html(a, query=""):
    return a.get(f"/admin/board{query}").get_data(as_text=True)


def test_search_by_name_room_purpose_and_date(as_user):
    a = as_user("admin")
    assert board_html(a, "?q=陳大文").count('class="bcard"') == 2      # user3：說明會＋面試
    assert board_html(a, "?q=user2").count('class="bcard"') == 2
    assert board_html(a, "?q=M301").count('class="bcard"') == 1
    assert board_html(a, "?q=讀書會").count('class="bcard"') == 1
    day = future(1)
    m, d = int(day[5:7]), int(day[8:10])
    assert board_html(a, f"?q={m}/{d}").count('class="bcard"') == 2    # 明天：讀書會＋說明會
    assert board_html(a, f"?q={day}").count('class="bcard"') == 2
    assert "找到 2 筆" in board_html(a, f"?q={day}")


def test_search_wildcards_are_literal(as_user):
    a = as_user("admin")
    assert board_html(a, "?q=%25").count('class="bcard"') == 0    # 搜「%」不會變成全部
    assert board_html(a, "?q=_").count('class="bcard"') == 0
    as_user("user1").book(day=future(6), purpose="100% 滿座")
    assert board_html(a, "?q=%25").count('class="bcard"') == 1


def test_search_no_result_and_clear(as_user):
    html = board_html(as_user("admin"), "?q=不存在的東西")
    assert "找到 0 筆" in html and "沒有符合的卡片" in html and "清除" in html


def test_ended_column_limit_and_show_all(as_user, app):
    from db import get_db
    with app.app_context():
        db = get_db()
        for i in range(35):
            db.execute("INSERT INTO reservations (user_id, room_id, day, start_time, end_time, purpose,"
                       " status) VALUES (2, 6, '2025-01-01', '08:00', '09:00', ?, 'returned')", (f"舊紀錄{i}",))
        db.commit()
    a = as_user("admin")
    html = board_html(a)
    ended = html.split('data-col="ended"')[1]
    assert ended.count('class="bcard"') == 30 and "看全部 37 筆" in ended
    assert 'data-ended-limit="30"' in html
    full = board_html(a, "?all=1")
    assert full.split('data-col="ended"')[1].count('class="bcard"') == 37
    assert 'data-ended-limit="0"' in full


# ---- 階段 6：流程漏洞 ----

def test_admin_action_runs_inside_write_lock(as_user, monkeypatch):
    """借出要先檢查架上數量再寫入，中間要鎖住，兩個管理員同時借出才不會都通過。"""
    import reservations as rsv
    from db import get_db
    seen = []
    real = rsv.transition

    def spy(db, *a, **kw):
        seen.append(db.in_transaction)
        return real(db, *a, **kw)

    monkeypatch.setattr(rsv, "transition", spy)
    a = as_user("admin")
    assert a.post("/api/admin/reservations/4/approve").status_code == 200
    assert a.post("/api/admin/reservations/999/approve").status_code == 404
    assert seen == [True, True]


def test_server_time_is_used_for_today(tmp_path):
    """週格子和日期欄的「今天」跟著伺服器的現在走（FIXED_NOW），不是電腦日期。"""
    from datetime import datetime
    from app import create_app
    from conftest import login, Api
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "t.db"),
                      "FIXED_NOW": datetime(2031, 5, 7, 9, 15)})   # 星期三
    c = app.test_client()
    login(c, "user1")
    html = c.get("/rooms").get_data(as_text=True)
    assert 'min="2031-05-07"' in html and 'data-week="2031-05-05"' in html
    assert 'data-now="2031-05-07T09:15"' in html
    week = Api(c).get("/api/rooms/1/week").get_json()
    assert week["start"] == "2031-05-05" and week["now"] == "2031-05-07T09:15"


def test_user_can_cancel_approved_from_mine(as_user):
    u = as_user("user1")
    # 3 號是 user1 已核准、明天的讀書會
    assert "取消預約" in u.get("/mine").get_data(as_text=True).split('id="r3"')[1].split("</article>")[0]
    u.client.post("/mine/3/cancel", data={"csrf_token": u.token})
    assert "已取消這筆預約" in u.get("/mine").get_data(as_text=True)


def test_board_noshow_api_and_button(as_user, app):
    from datetime import datetime, timedelta
    a = as_user("admin")
    # 範例 3 號（已核准）還沒過時段：不能標記
    assert a.post("/api/admin/reservations/3/noshow").status_code == 422
    app.config["FIXED_NOW"] = datetime.now() + timedelta(days=2)
    html = a.get("/admin/board").get_data(as_text=True)
    assert 'data-action="noshow"' in html.split('id="b3"')[1].split("</article>")[0]
    body = a.post("/api/admin/reservations/3/noshow").get_json()
    assert body["column"] == "ended" and body["status"] == "no_show" and "未領用" in body["html"]


def test_old_database_is_migrated(tmp_path):
    """舊版資料庫（沒有 no_show 狀態和處理人欄位）啟動時自動升級，資料保留。"""
    import sqlite3
    from app import create_app
    path = tmp_path / "old.db"
    app = create_app({"TESTING": True, "DATABASE": str(path)})
    con = sqlite3.connect(path)
    old = (
        "CREATE TABLE reservations (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,"
        " room_id INTEGER NOT NULL, day TEXT NOT NULL, start_time TEXT NOT NULL, end_time TEXT NOT NULL,"
        " purpose TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending',"
        " 'approved', 'checked_out', 'returned', 'rejected', 'cancelled')), review_note TEXT NOT NULL"
        " DEFAULT '', reviewed_by INTEGER, reviewed_at TEXT, checked_out_at TEXT, returned_at TEXT,"
        " created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')))")
    con.executescript(
        "PRAGMA foreign_keys=OFF; CREATE TABLE r_copy AS SELECT id, user_id, room_id, day, start_time,"
        " end_time, purpose, status, review_note, reviewed_by, reviewed_at, checked_out_at, returned_at,"
        f" created_at FROM reservations; DROP TABLE reservations; {old};"
        " INSERT INTO reservations SELECT * FROM r_copy; DROP TABLE r_copy;")
    con.close()

    app = create_app({"TESTING": True, "DATABASE": str(path)})
    with app.app_context():
        from db import get_db
        db = get_db()
        cols = {r[1] for r in db.execute("PRAGMA table_info(reservations)")}
        assert {"checked_out_by", "returned_by", "closed_by", "closed_at"} <= cols
        assert db.execute("SELECT COUNT(*) FROM reservations").fetchone()[0] == 6
        assert db.execute("SELECT COUNT(*) FROM reservation_items").fetchone()[0] > 0
        db.execute("UPDATE reservations SET status = 'no_show' WHERE id = 3")
        db.commit()
