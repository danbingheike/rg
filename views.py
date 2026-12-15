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
        d = rsv.current_time().date()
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
        today=rsv.current_time().date().isoformat(),
        now=rsv.current_time().strftime("%Y-%m-%dT%H:%M"),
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
                           can_cancel=rsv.can_cancel,
                           week_of=lambda day: week_start(day).isoformat())


@bp.post("/mine/<int:reservation_id>/cancel")
@login_required
def cancel(reservation_id):
    if rsv.cancel(get_db(), reservation_id, g.user["id"]):
        flash("已取消這筆預約，時段和物品已經釋出。", "ok")
    else:
        flash("只能取消自己待審核、或已核准但還沒開始的預約；已開始的請找管理員。", "error")
    return redirect(url_for("main.mine"))


BOARD_COLUMNS = [
    # key, 標題, 說明, 包含的狀態
    ("pending", "待審核", "核准或退件（退件要寫原因）", ("pending",)),
    ("approved", "待領用", "來拿鑰匙和物品時按「註記借出」", ("approved",)),
    ("checked_out", "借出中", "歸還時確認物品，按「註記歸還」", ("checked_out",)),
    ("ended", "已結束", "已歸還、退件、取消、未領用", rsv.ENDED),
]
ENDED_LIMIT = 30


def board_columns(db, q="", show_all=False):
    extra, extra_args = rsv.search_clause(q)
    cols = []
    for key, title, hint, statuses in BOARD_COLUMNS:
        marks = ",".join("?" * len(statuses))
        where, args = f"r.status IN ({marks}){extra}", (*statuses, *extra_args)
        if key == "ended":
            # 沒搜尋時只列最近 30 筆；搜尋或按「看全部」就全列
            limit = None if (q or show_all) else ENDED_LIMIT
            cards = rsv.fetch_cards(db, where, args, order="r.day DESC, r.start_time DESC", limit=limit)
            total = db.execute(
                "SELECT COUNT(*) FROM reservations r JOIN rooms rm ON rm.id = r.room_id"
                f" JOIN users u ON u.id = r.user_id WHERE {where}", args).fetchone()[0]
        else:
            cards = rsv.fetch_cards(db, where, args)
            total = len(cards)
        cols.append({"key": key, "title": title, "hint": hint, "cards": rsv.add_flags(cards),
                     "total": total})
    return cols


@bp.get("/admin/board")
@admin_required
def board():
    q = request.args.get("q", "").strip()
    show_all = request.args.get("all") == "1"
    columns = board_columns(get_db(), q, show_all)
    return render_template("board.html", columns=columns, q=q, show_all=show_all,
                           found=sum(c["total"] for c in columns), limit=ENDED_LIMIT)
