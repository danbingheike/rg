DROP TABLE IF EXISTS reservation_items;
DROP TABLE IF EXISTS reservations;
DROP TABLE IF EXISTS items;
DROP TABLE IF EXISTS rooms;
DROP TABLE IF EXISTS users;

CREATE TABLE users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE,
    password_hash TEXT    NOT NULL,
    name          TEXT    NOT NULL,
    role          TEXT    NOT NULL CHECK (role IN ('user', 'admin'))
);

-- 測試用空間：事先建好，不做增刪改
CREATE TABLE rooms (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    code     TEXT    NOT NULL UNIQUE,
    name     TEXT    NOT NULL,
    capacity INTEGER NOT NULL
);

CREATE TABLE items (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name     TEXT    NOT NULL UNIQUE,
    quantity INTEGER NOT NULL CHECK (quantity >= 0)
);

-- status：pending 待審核 → approved 已核准 → checked_out 借出中 → returned 已歸還
--         另有 rejected 已退件、cancelled 已取消（申請人）、no_show 未領用（時段過了沒來拿，管理員結案）
CREATE TABLE reservations (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL REFERENCES users (id),
    room_id        INTEGER NOT NULL REFERENCES rooms (id),
    day            TEXT    NOT NULL,                 -- YYYY-MM-DD
    start_time     TEXT    NOT NULL,                 -- HH:MM
    end_time       TEXT    NOT NULL,                 -- HH:MM
    purpose        TEXT    NOT NULL,
    status         TEXT    NOT NULL DEFAULT 'pending'
                   CHECK (status IN ('pending', 'approved', 'checked_out',
                                     'returned', 'rejected', 'cancelled', 'no_show')),
    review_note    TEXT    NOT NULL DEFAULT '',
    reviewed_by    INTEGER REFERENCES users (id),
    reviewed_at    TEXT,
    checked_out_at TEXT,
    checked_out_by INTEGER REFERENCES users (id),
    returned_at    TEXT,
    returned_by    INTEGER REFERENCES users (id),
    closed_at      TEXT,                             -- 取消或未領用結案的時間
    closed_by      INTEGER REFERENCES users (id),    -- 取消的申請人／結案的管理員
    created_at     TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    CHECK (start_time < end_time)
);

CREATE INDEX idx_reservations_room_day ON reservations (room_id, day);
CREATE INDEX idx_reservations_user ON reservations (user_id);

CREATE TABLE reservation_items (
    reservation_id INTEGER NOT NULL REFERENCES reservations (id) ON DELETE CASCADE,
    item_id        INTEGER NOT NULL REFERENCES items (id),
    qty            INTEGER NOT NULL CHECK (qty > 0),
    PRIMARY KEY (reservation_id, item_id)
);
