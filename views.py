"""頁面路由：預約教室、我的借用、管理員看板。"""
from datetime import date, timedelta

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

import reservations as rsv
from auth import admin_required, login_required
from db import get_db

bp = Blueprint("main", __name__)


@bp.app_context_processor
def inject_pending_count():
    if g.get("user") is None or g.user["role"] != "admin":
        return {"pending_count": 0}
    n = get_db().execute("SELECT COUNT(*) FROM reservations WHERE status = 'pending'").fetchone()[0]
    return {"pending_count": n}


def week_start(value):
    """任一天 → 那一週的星期一；格式不對就用今天。"""
    try:
        d = date.fromisoformat(value or "")
    except ValueError:
        d = date.today()
    return d - timedelta(days=d.weekday())


@bp.get("/rooms")
@login_required
def rooms():
    db = get_db()
    # 沒指定週 → 顯示最近還能預約的那一週（例如週日晚上直接跳到下週）
    monday = week_start(request.args.get("week") or rsv.first_bookable_day().isoformat())
    sunday = monday + timedelta(days=6)
    room_list = db.execute(
        "SELECT r.*, (SELECT COUNT(*) FROM reservations x WHERE x.room_id = r.id"
        "  AND x.day BETWEEN ? AND ? AND x.status IN ('pending', 'approved', 'checked_out', 'returned'))"
        " AS week_count FROM rooms r ORDER BY r.code",
        (monday.isoformat(), sunday.isoformat()),
    ).fetchall()
    room_id = request.args.get("room", type=int) or room_list[0]["id"]
    room = next((r for r in room_list if r["id"] == room_id), None)
    if room is None:
        abort(404)
    return render_template(
        "rooms.html", rooms=room_list, room=room, monday=monday, sunday=sunday,
        items=db.execute("SELECT * FROM items ORDER BY id").fetchall(),
        slots=rsv.time_slots(),
        prev_week=(monday - timedelta(days=7)).isoformat(),
        next_week=(monday + timedelta(days=7)).isoformat(),
        this_week=week_start(None).isoformat(),
        today=date.today().isoformat(),
    )


@bp.get("/mine")
@login_required
def mine():
    db = get_db()
    show = request.args.get("show", "active")
    if show not in ("active", "done"):
        show = "active"
    ended = ",".join("?" * len(rsv.ENDED))
    active = rsv.fetch_cards(db, f"r.user_id = ? AND r.status NOT IN ({ended})",
                             (g.user["id"], *rsv.ENDED))
    done = rsv.fetch_cards(db, f"r.user_id = ? AND r.status IN ({ended})",
                           (g.user["id"], *rsv.ENDED), order="r.day DESC, r.start_time DESC")
    return render_template("mine.html", show=show, cards=active if show == "active" else done,
                           counts={"active": len(active), "done": len(done)}, steps=rsv.steps,
                           week_of=lambda day: week_start(day).isoformat())


@bp.post("/mine/<int:reservation_id>/cancel")
@login_required
def cancel(reservation_id):
    if rsv.cancel(get_db(), reservation_id, g.user["id"]):
        flash("已取消這筆預約，時段和物品已經釋出。", "ok")
    else:
        flash("只能取消自己還在待審核的預約。", "error")
    return redirect(url_for("main.mine"))


@bp.get("/admin/board")
@admin_required
def board():
    return render_template("placeholder.html", heading="借用看板",
                           message="管理員看板：階段 4 製作中。")
