"""給前端 fetch 用的 JSON API。"""
from datetime import date, timedelta

from flask import Blueprint, abort, g, render_template, request

import reservations as rsv
from auth import admin_required, login_required
from db import get_db
from views import week_start

bp = Blueprint("api", __name__, url_prefix="/api")

# 週格子上要畫出來的狀態（退件、取消不佔時段，不畫）
SHOWN = ("pending", "approved", "checked_out", "returned")


@bp.get("/rooms/<int:room_id>/week")
@login_required
def room_week(room_id):
    db = get_db()
    room = db.execute("SELECT * FROM rooms WHERE id = ?", (room_id,)).fetchone()
    if room is None:
        abort(404)
    monday = week_start(request.args.get("start"))
    sunday = monday + timedelta(days=6)
    rows = db.execute(
        "SELECT r.*, u.name AS user_name FROM reservations r JOIN users u ON u.id = r.user_id"
        " WHERE r.room_id = ? AND r.day BETWEEN ? AND ? AND r.status IN (?, ?, ?, ?)"
        " ORDER BY r.day, r.start_time",
        (room_id, monday.isoformat(), sunday.isoformat(), *SHOWN),
    ).fetchall()

    is_admin = g.user["role"] == "admin"
    out = []
    for r in rows:
        mine = r["user_id"] == g.user["id"]
        visible = mine or is_admin  # 別人的預約只顯示「已被預約」，不露出用途和姓名
        out.append({
            "id": r["id"],
            "day": r["day"],
            "start": r["start_time"],
            "end": r["end_time"],
            "status": r["status"],
            "status_label": rsv.STATUS_LABELS[r["status"]],
            "mine": mine,
            "purpose": r["purpose"] if visible else "已被預約",
            "user": r["user_name"] if is_admin else None,
        })
    return {
        "room": {"id": room["id"], "code": room["code"], "name": room["name"]},
        "start": monday.isoformat(),
        "open": rsv.OPEN,
        "close": rsv.CLOSE,
        "slot_minutes": rsv.SLOT_MINUTES,
        "now": rsv.current_time().strftime("%Y-%m-%dT%H:%M"),  # 前端判斷「已過去」用伺服器的時間
        "reservations": out,
    }


@bp.get("/availability")
@login_required
def availability():
    """某個時段每樣物品還剩多少，抽屜改時間時即時更新。"""
    day = request.args.get("day", "")
    start, end = request.args.get("start", ""), request.args.get("end", "")
    if not (rsv.valid_time(start) and rsv.valid_time(end) and start < end):
        return {"error": "時間不正確"}, 400
    try:
        date.fromisoformat(day)
    except ValueError:
        return {"error": "日期不正確"}, 400
    return {"items": rsv.available_items(get_db(), day, start, end)}


@bp.post("/reservations")
@login_required
def create_reservation():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return {"errors": ["資料格式不正確"]}, 400
    db = get_db()
    # 鎖住寫入，避免兩個人同時搶同一個時段都通過檢查
    db.execute("BEGIN IMMEDIATE")
    clean, errors = rsv.validate_new(db, data)
    if errors:
        db.rollback()
        return {"errors": errors}, 422
    new_id = rsv.create(db, g.user["id"], clean)
    return {"id": new_id, "message": "已送出預約，等待管理員審核"}, 201


@bp.post("/admin/reservations/<int:reservation_id>/<action>")
@admin_required
def admin_action(reservation_id, action):
    """看板上的核准／退件／借出／歸還；回傳更新後的卡片 HTML，前端直接換上去。"""
    data = request.get_json(silent=True) or {}
    db = get_db()
    # 鎖住寫入：借出要先查架上數量再寫入，兩個管理員同時操作才不會都通過檢查
    db.execute("BEGIN IMMEDIATE")
    error = rsv.transition(db, reservation_id, action, g.user["id"], data.get("note", ""))
    if error:
        db.rollback()
        code, message = error
        return {"errors": [message]}, code
    card = rsv.add_flags(rsv.fetch_cards(db, "r.id = ?", (reservation_id,)))[0]
    pending = db.execute("SELECT COUNT(*) FROM reservations WHERE status = 'pending'").fetchone()[0]
    column = card["status"] if card["status"] not in rsv.ENDED else "ended"
    return {
        "status": card["status"],
        "column": column,
        "html": render_template("_board_card.html", r=card),
        "pending_count": pending,
        "message": f"已{rsv.TRANSITIONS[action][2]}：{card['purpose']}",
    }
