"""預約的商業規則：時間檢查、教室重疊、物品剩餘數量。

路由只負責收資料、回應；規則都放這裡，方便測試。
"""
import re
from datetime import date, datetime, timedelta

from flask import current_app

OPEN, CLOSE = "08:00", "22:00"
SLOT_MINUTES = 30

# 這些狀態會佔住教室與物品
ACTIVE = ("pending", "approved", "checked_out")

STATUS_LABELS = {
    "pending": "待審核",
    "approved": "已核准",
    "checked_out": "借出中",
    "returned": "已歸還",
    "rejected": "已退件",
    "cancelled": "已取消",
    "no_show": "未領用",
}

def current_time():
    """現在時間。測試可以用設定 FIXED_NOW 把時間固定住。"""
    try:
        fixed = current_app.config.get("FIXED_NOW")
    except RuntimeError:  # 不在 Flask 裡（單元測試直接呼叫）
        fixed = None
    return fixed or datetime.now()


_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def first_bookable_day(now=None):
    """還能預約的第一天：今天最後一格（21:30）開始前是今天，之後是明天。"""
    now = now or current_time()
    last_start = time_slots()[-2]
    if now.strftime("%H:%M") < last_start:
        return now.date()
    return now.date() + timedelta(days=1)


def valid_time(value):
    """HH:MM，且落在 30 分鐘的格線上。"""
    m = _TIME_RE.match(value or "")
    return bool(m) and int(m.group(2)) % SLOT_MINUTES == 0


def time_slots():
    """08:00、08:30 … 22:00，給下拉選單用。"""
    out, h, m = [], 8, 0
    while f"{h:02d}:{m:02d}" <= CLOSE:
        out.append(f"{h:02d}:{m:02d}")
        m += SLOT_MINUTES
        h, m = h + m // 60, m % 60
    return out


def overlapping(db, room_id, day, start, end, exclude_id=None):
    """同一教室、同一天、時段重疊、而且仍有效的預約。"""
    return db.execute(
        "SELECT * FROM reservations WHERE room_id = ? AND day = ? AND status IN (?, ?, ?)"
        " AND start_time < ? AND end_time > ? AND id IS NOT ?",
        (room_id, day, *ACTIVE, end, start, exclude_id),
    ).fetchall()


def available_items(db, day, start, end, exclude_id=None, now=None):
    """每樣物品在這個時段還剩多少（所有教室共用同一批物品）。

    一般只扣時段重疊的預約；但借出後逾時還沒歸還的，物品不在架上，
    之後任何時段都要扣，直到歸還為止。
    """
    now = now or current_time()
    today, hm = now.date().isoformat(), now.strftime("%H:%M")
    rows = db.execute(
        "SELECT i.id, i.name, i.quantity,"
        " i.quantity - COALESCE((SELECT SUM(ri.qty) FROM reservation_items ri"
        "   JOIN reservations r ON r.id = ri.reservation_id"
        "   WHERE ri.item_id = i.id AND r.id IS NOT ? AND ("
        "     (r.status IN (?, ?, ?) AND r.day = ? AND r.start_time < ? AND r.end_time > ?)"
        "     OR (r.status = 'checked_out' AND (r.day < ? OR (r.day = ? AND r.end_time <= ?)))"
        "   )), 0) AS remaining"
        " FROM items i ORDER BY i.id",
        (exclude_id, *ACTIVE, day, end, start, today, today, hm),
    ).fetchall()
    return [dict(r) for r in rows]


def short_on_shelf(db, reservation_id):
    """要借出這筆時，架上不夠的物品：[(名稱, 架上數量)]。架上＝總數－其他借出中還沒還的。"""
    rows = db.execute(
        "SELECT i.name, ri.qty,"
        " i.quantity - COALESCE((SELECT SUM(o.qty) FROM reservation_items o"
        "   JOIN reservations r ON r.id = o.reservation_id"
        "   WHERE o.item_id = i.id AND r.status = 'checked_out' AND r.id != ?), 0) AS shelf"
        " FROM reservation_items ri JOIN items i ON i.id = ri.item_id"
        " WHERE ri.reservation_id = ? ORDER BY i.id",
        (reservation_id, reservation_id),
    ).fetchall()
    return [(r["name"], max(r["shelf"], 0)) for r in rows if r["shelf"] < r["qty"]]


def validate_new(db, data, now=None):
    """檢查一筆新預約。回傳 (整理好的資料, 錯誤訊息清單)。"""
    now = now or current_time()
    errors = []

    try:
        room_id = int(data.get("room_id"))
    except (TypeError, ValueError):
        room_id = None
    room = room_id and db.execute("SELECT * FROM rooms WHERE id = ?", (room_id,)).fetchone()
    if not room:
        errors.append("請選擇教室")

    day = str(data.get("day") or "")
    try:
        day_date = date.fromisoformat(day)
    except ValueError:
        day_date = None
        errors.append("日期格式不正確")

    start, end = str(data.get("start") or ""), str(data.get("end") or "")
    if not (valid_time(start) and valid_time(end)):
        errors.append("時間要以 30 分鐘為單位")
    elif not (OPEN <= start < end <= CLOSE):
        errors.append(f"時間要在 {OPEN}～{CLOSE} 之間，且結束晚於開始")
    elif day_date and (day_date < now.date()
                       or (day_date == now.date() and start <= now.strftime("%H:%M"))):
        errors.append("不能預約已經過去的時間")

    purpose = str(data.get("purpose") or "").strip()
    if not purpose:
        errors.append("請填寫用途")
    elif len(purpose) > 100:
        errors.append("用途請在 100 字以內")

    items = {}
    raw_items = data.get("items") or {}
    if not isinstance(raw_items, dict):
        raw_items = {}
    for key, qty in raw_items.items():
        try:
            item_id, qty = int(key), int(qty)
        except (TypeError, ValueError):
            errors.append("物品數量不正確")
            continue
        if qty < 0:
            errors.append("物品數量不正確")
        elif qty > 0:
            items[item_id] = qty

    if errors:
        return None, errors

    if overlapping(db, room_id, day, start, end):
        errors.append("這個時段教室已經有人預約了，請換一個時間")

    stock = {i["id"]: i for i in available_items(db, day, start, end, now=now)}
    for item_id, qty in items.items():
        item = stock.get(item_id)
        if item is None:
            errors.append("找不到這項物品")
        elif qty > item["remaining"]:
            errors.append(f"{item['name']}這個時段只剩 {max(item['remaining'], 0)} 個")

    clean = {"room_id": room_id, "day": day, "start": start, "end": end,
             "purpose": purpose, "items": items}
    return (None, errors) if errors else (clean, [])


def create(db, user_id, clean):
    cur = db.execute(
        "INSERT INTO reservations (user_id, room_id, day, start_time, end_time, purpose)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, clean["room_id"], clean["day"], clean["start"], clean["end"], clean["purpose"]),
    )
    db.executemany(
        "INSERT INTO reservation_items (reservation_id, item_id, qty) VALUES (?, ?, ?)",
        [(cur.lastrowid, i, q) for i, q in clean["items"].items()],
    )
    db.commit()
    return cur.lastrowid


# ---- 顯示用：把預約整理成卡片需要的資料 ----

ENDED = ("returned", "rejected", "cancelled", "no_show")
WEEKDAYS = "一二三四五六日"


def fetch_cards(db, where="1 = 1", params=(), order="r.day, r.start_time", limit=None):
    """預約＋教室＋申請人＋物品清單，給「我的借用」和管理員看板共用。"""
    sql = (
        "SELECT r.*, rm.code AS room_code, rm.name AS room_name,"
        " u.name AS user_name, u.username, rv.name AS reviewer_name,"
        " co.name AS checkout_name, rt.name AS return_name, cl.name AS closed_name"
        " FROM reservations r JOIN rooms rm ON rm.id = r.room_id"
        " JOIN users u ON u.id = r.user_id LEFT JOIN users rv ON rv.id = r.reviewed_by"
        " LEFT JOIN users co ON co.id = r.checked_out_by LEFT JOIN users rt ON rt.id = r.returned_by"
        " LEFT JOIN users cl ON cl.id = r.closed_by"
        f" WHERE {where} ORDER BY {order}"
    )
    if limit:
        sql += f" LIMIT {int(limit)}"
    rows = [dict(r) for r in db.execute(sql, params).fetchall()]
    if not rows:
        return rows
    marks = ",".join("?" * len(rows))
    items = {}
    for it in db.execute(
        "SELECT ri.reservation_id, i.name, ri.qty FROM reservation_items ri"
        f" JOIN items i ON i.id = ri.item_id WHERE ri.reservation_id IN ({marks}) ORDER BY i.id",
        [r["id"] for r in rows],
    ):
        items.setdefault(it["reservation_id"], []).append({"name": it["name"], "qty": it["qty"]})
    for r in rows:
        d = date.fromisoformat(r["day"])
        r["items"] = items.get(r["id"], [])
        r["status_label"] = STATUS_LABELS[r["status"]]
        r["day_label"] = f"{d.month}/{d.day}（{WEEKDAYS[d.weekday()]}）"
    return rows


def search_clause(q):
    """看板搜尋：申請人（姓名、帳號）、教室（代碼、名稱）、用途、日期（2026-12-14 或 12/14）。"""
    q = (q or "").strip()[:50]
    if not q:
        return "", ()
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    like = f"%{escaped}%"
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})", q)
    day_like = f"%-{int(m[1]):02d}-{int(m[2]):02d}" if m else like
    cols = ["u.name", "u.username", "rm.code", "rm.name", "r.purpose"]
    sql = " AND (" + " OR ".join(f"{c} LIKE ? ESCAPE '\\'" for c in cols) + " OR r.day LIKE ? ESCAPE '\\')"
    return sql, (like,) * len(cols) + (day_like,)


def steps(r):
    """進度條：申請 → 核准 → 領用 → 歸還；退件、取消、未領用在中途結束。"""
    if r["status"] == "rejected":
        return [("申請", r["created_at"], "done"), ("退件", r["reviewed_at"], "bad")]
    if r["status"] in ("cancelled", "no_show"):
        out = [("申請", r["created_at"], "done")]
        if r["reviewed_at"] or r["status"] == "no_show":  # 核准後才取消；未領用一定核准過
            out.append(("核准", r["reviewed_at"], "done"))
        if r["status"] == "cancelled":
            return out + [("已取消", r["closed_at"], "off")]
        return out + [("未領用", r["closed_at"], "bad")]
    order = ["pending", "approved", "checked_out", "returned"]
    reached = order.index(r["status"])
    labels = [("申請", r["created_at"]), ("核准", r["reviewed_at"]),
              ("領用", r["checked_out_at"]), ("歸還", r["returned_at"])]
    out = []
    for i, (label, when) in enumerate(labels):
        state = "done" if i <= reached else ("next" if i == reached + 1 else "todo")
        out.append((label, when, state))
    return out


def can_cancel(r, now=None):
    """申請人能不能取消：待審核隨時可以；已核准要在借用時段開始前（開始後交給管理員處理）。"""
    now = now or current_time()
    if r["status"] == "pending":
        return True
    started = (r["day"], r["start_time"]) <= (now.date().isoformat(), now.strftime("%H:%M"))
    return r["status"] == "approved" and not started


def cancel(db, reservation_id, user_id, now=None):
    """申請人取消自己的預約。成功回 True。"""
    now = now or current_time()
    r = db.execute("SELECT * FROM reservations WHERE id = ? AND user_id = ?",
                   (reservation_id, user_id)).fetchone()
    if r is None or not can_cancel(r, now):
        return False
    cur = db.execute(
        "UPDATE reservations SET status = 'cancelled', closed_at = ?, closed_by = ?"
        " WHERE id = ? AND status = ?",  # 狀態再確認一次：同時被管理員處理就不取消
        (now.strftime("%Y-%m-%d %H:%M:%S"), user_id, reservation_id, r["status"]),
    )
    db.commit()
    return cur.rowcount == 1


def add_flags(cards, now=None):
    """看板卡片上的小標籤：今天、已過時段、未領用、逾時未還。"""
    now = now or current_time()
    today, hm = now.date().isoformat(), now.strftime("%H:%M")
    for r in cards:
        ended = r["day"] < today or (r["day"] == today and r["end_time"] <= hm)
        flags = []
        if r["day"] == today:
            flags.append(("今天", "is-today"))
        if ended and r["status"] == "pending":
            flags.append(("已過時段", "is-bad"))
        elif ended and r["status"] == "approved":
            flags.append(("未領用", "is-bad"))
        elif ended and r["status"] == "checked_out":
            flags.append(("逾時未還", "is-bad"))
        r["flags"] = flags
    return cards


# ---- 管理員操作：狀態只能照順序走 ----

TRANSITIONS = {
    # 動作: (目前必須是, 變成, 中文)
    "approve": ("pending", "approved", "核准"),
    "reject": ("pending", "rejected", "退件"),
    "checkout": ("approved", "checked_out", "註記借出"),
    "return": ("checked_out", "returned", "註記歸還"),
    "noshow": ("approved", "no_show", "標記未領用"),
}


def transition(db, reservation_id, action, admin_id, note="", now=None):
    """執行一個管理員動作。成功回 None，失敗回 (HTTP 狀態碼, 錯誤訊息)。"""
    now = now or current_time()
    if action not in TRANSITIONS:
        return 404, "不支援的操作"
    frm, to, label = TRANSITIONS[action]
    note = (note or "").strip()
    if action == "reject" and not note:
        return 422, "退件請寫原因，申請人才知道怎麼調整"
    if len(note) > 200:
        return 422, "意見請在 200 字以內"

    r = db.execute("SELECT * FROM reservations WHERE id = ?", (reservation_id,)).fetchone()
    if r is None:
        return 404, "找不到這筆預約"
    if r["status"] != frm:
        return 409, f"這筆預約目前是「{STATUS_LABELS[r['status']]}」，不能{label}"
    over = r["day"] < now.date().isoformat() or (
        r["day"] == now.date().isoformat() and r["end_time"] <= now.strftime("%H:%M"))
    if action in ("approve", "checkout") and over:
        return 422, f"這筆預約的時段已經過了，不能{label}" + ("，請改用退件" if action == "approve" else "")

    if action == "noshow" and not over:
        return 422, "時段還沒結束，不能標記未領用"

    if action == "checkout" and r["day"] > now.date().isoformat():
        return 422, "還沒到借用日期，當天再來領用"

    if action == "checkout":
        short = short_on_shelf(db, reservation_id)
        if short:
            return 422, "、".join(f"{name}架上只剩 {n} 個" for name, n in short) + "（有借用還沒歸還），先等歸還再借出"

    stamp = now.strftime("%Y-%m-%d %H:%M:%S")
    if action in ("approve", "reject"):
        sql = ("UPDATE reservations SET status = ?, review_note = ?, reviewed_by = ?, reviewed_at = ?"
               " WHERE id = ? AND status = ?")
        args = (to, note, admin_id, stamp, reservation_id, frm)
    else:
        at, by = {"checkout": ("checked_out_at", "checked_out_by"),
                  "return": ("returned_at", "returned_by"),
                  "noshow": ("closed_at", "closed_by")}[action]
        sql = f"UPDATE reservations SET status = ?, {at} = ?, {by} = ? WHERE id = ? AND status = ?"
        args = (to, stamp, admin_id, reservation_id, frm)
    # WHERE 再確認一次狀態：兩個管理員同時按，只有一個會成功
    if db.execute(sql, args).rowcount != 1:
        db.rollback()
        return 409, "這筆預約剛被別人處理了，請重新整理"
    db.commit()
    return None
