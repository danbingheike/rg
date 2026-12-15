"""資料庫連線、建表與範例資料。

重建資料庫：python -m flask --app app init-db
"""
import re
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import functools

import click
from flask import current_app, g
from flask.cli import with_appcontext
from werkzeug.security import generate_password_hash

SCHEMA = Path(__file__).with_name("schema.sql")

USERS = [
    # (帳號, 密碼, 姓名, 角色) — 僅供 demo
    ("admin", "admin123", "管理員", "admin"),
    ("user1", "user123", "王小明", "user"),
    ("user2", "user123", "林小華", "user"),
    ("user3", "user123", "陳大文", "user"),
]

ROOMS = [
    ("M101", "管院 101 普通教室", 60),
    ("M102", "管院 102 普通教室", 60),
    ("M201", "管院 201 電腦教室", 50),
    ("M202", "管院 202 研討室", 20),
    ("M301", "管院 301 會議室", 16),
    ("MB01", "管院 B1 演講廳", 150),
]

ITEMS = [
    ("教室鑰匙", 10),
    ("投影筆", 5),
    ("筆電", 3),
    ("延長線", 6),
    ("無線麥克風", 4),
]


@functools.lru_cache(maxsize=None)
def _hash(password):
    # 同一次執行裡同樣的密碼只雜湊一次（重建資料庫、跑測試比較快）
    return generate_password_hash(password)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(today=None):
    db = get_db()
    db.executescript(SCHEMA.read_text(encoding="utf-8"))
    seed(db, today or date.today())
    db.commit()


def seed(db, today):
    db.executemany(
        "INSERT INTO users (username, password_hash, name, role) VALUES (?, ?, ?, ?)",
        [(u, _hash(p), n, r) for u, p, n, r in USERS],
    )
    db.executemany("INSERT INTO rooms (code, name, capacity) VALUES (?, ?, ?)", ROOMS)
    db.executemany("INSERT INTO items (name, quantity) VALUES (?, ?)", ITEMS)

    # 範例預約以「建資料庫的那天」為準，前後幾天，demo 時每個狀態都看得到
    d = lambda offset: (today + timedelta(days=offset)).isoformat()  # noqa: E731
    samples = [
        # user, room, day, start, end, purpose, status, review_note, items
        (2, 1, d(-2), "10:00", "12:00", "專題討論", "returned", "", {1: 1, 2: 1}),
        (3, 1, d(0), "13:00", "15:00", "社團幹部會議", "checked_out", "", {1: 1, 4: 1}),
        (2, 3, d(1), "09:00", "12:00", "程式設計讀書會", "approved", "請準時歸還鑰匙", {1: 1, 3: 2}),
        (4, 1, d(1), "14:00", "16:00", "系學會說明會", "pending", "", {1: 1, 2: 1, 5: 2}),
        (3, 4, d(2), "18:00", "20:00", "期末報告排練", "pending", "", {1: 1, 3: 1}),
        (4, 5, d(3), "10:00", "11:00", "小組面試", "rejected", "該時段會議室已保留給系務會議", {}),
    ]
    for user_id, room_id, day, start, end, purpose, status, note, items in samples:
        cur = db.execute(
            "INSERT INTO reservations (user_id, room_id, day, start_time, end_time,"
            " purpose, status, review_note) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, room_id, day, start, end, purpose, status, note),
        )
        db.executemany(
            "INSERT INTO reservation_items (reservation_id, item_id, qty) VALUES (?, ?, ?)",
            [(cur.lastrowid, item_id, qty) for item_id, qty in items.items()],
        )
        if status not in ("pending", "cancelled"):
            db.execute(
                "UPDATE reservations SET reviewed_by = 1, reviewed_at = datetime('now', 'localtime')"
                " WHERE id = ?",
                (cur.lastrowid,),
            )
        if status in ("checked_out", "returned"):
            db.execute(
                "UPDATE reservations SET checked_out_at = datetime('now', 'localtime'), checked_out_by = 1"
                " WHERE id = ?",
                (cur.lastrowid,),
            )
        if status == "returned":
            db.execute(
                "UPDATE reservations SET returned_at = datetime('now', 'localtime'), returned_by = 1"
                " WHERE id = ?",
                (cur.lastrowid,),
            )


def migrate(db):
    """舊版資料庫升級：加上 no_show 狀態與處理人欄位，原有資料保留。

    SQLite 改不了 CHECK 條件，只能照官方做法：建新表 → 複製 → 刪舊表 → 改名。
    """
    cols = [r[1] for r in db.execute("PRAGMA table_info(reservations)")]
    if "closed_at" in cols:
        return
    schema = SCHEMA.read_text(encoding="utf-8")
    table = re.search(r"CREATE TABLE reservations \(.*?\n\);", schema, re.S).group(0)
    indexes = re.findall(r"CREATE INDEX idx_reservations\w* ON reservations \(.*?\);", schema)
    keep = ", ".join(cols)
    db.commit()
    db.executescript(
        "PRAGMA foreign_keys = OFF;"  # 不然刪舊表會連帶刪掉 reservation_items
        "BEGIN;"
        + table.replace("CREATE TABLE reservations", "CREATE TABLE reservations_new")
        + f"INSERT INTO reservations_new ({keep}) SELECT {keep} FROM reservations;"
        "DROP TABLE reservations;"
        "ALTER TABLE reservations_new RENAME TO reservations;"
        + "".join(indexes)
        + "COMMIT;"
        "PRAGMA foreign_keys = ON;"
    )


@click.command("init-db")
@with_appcontext
def init_db_command():
    """清空並重建資料庫，放入範例資料。"""
    init_db()
    click.echo("資料庫已重建：" + current_app.config["DATABASE"])


def init_app(app):
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)
    with app.app_context():
        if not Path(app.config["DATABASE"]).exists():
            init_db()
        else:
            migrate(get_db())
