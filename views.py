"""頁面路由：預約教室、我的借用、管理員看板。"""
from flask import Blueprint, g, render_template

from auth import admin_required, login_required
from db import get_db

bp = Blueprint("main", __name__)


@bp.app_context_processor
def inject_pending_count():
    if g.get("user") is None or g.user["role"] != "admin":
        return {"pending_count": 0}
    n = get_db().execute("SELECT COUNT(*) FROM reservations WHERE status = 'pending'").fetchone()[0]
    return {"pending_count": n}


@bp.get("/rooms")
@login_required
def rooms():
    return render_template("placeholder.html", heading="預約教室",
                           message="教室列表與週格子：階段 2 製作中。")


@bp.get("/mine")
@login_required
def mine():
    return render_template("placeholder.html", heading="我的借用",
                           message="借用紀錄卡片：階段 3 製作中。")


@bp.get("/admin/board")
@admin_required
def board():
    return render_template("placeholder.html", heading="借用看板",
                           message="管理員看板：階段 4 製作中。")
