"""登入、登出、權限裝飾器與 CSRF 防護。

帳號註冊與審核不在本模組範圍，帳號由範例資料預先建好。
"""
import functools
import secrets

from flask import (Blueprint, abort, flash, g, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash

from db import get_db

bp = Blueprint("auth", __name__)


@bp.before_app_request
def load_user():
    user_id = session.get("user_id")
    g.user = None
    if user_id is not None:
        g.user = get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def login_required(view):
    @functools.wraps(view)
    def wrapped(**kwargs):
        if g.user is None:
            if request.path.startswith("/api/"):
                return {"error": "請先登入"}, 401
            return redirect(url_for("auth.login", next=request.path))
        return view(**kwargs)

    return wrapped


def admin_required(view):
    @login_required
    @functools.wraps(view)
    def wrapped(**kwargs):
        if g.user["role"] != "admin":
            abort(403, description="只有管理員可以使用這個功能")
        return view(**kwargs)

    return wrapped


# ---- CSRF：表單帶隱藏欄位 csrf_token，fetch 帶標頭 X-CSRF-Token ----

def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


@bp.before_app_request
def check_csrf():
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return None
    sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")
    expected = session.get("csrf", "")
    if not expected or not secrets.compare_digest(sent, expected):
        abort(400, description="表單已過期，請重新整理頁面再試一次。")
    return None


@bp.app_context_processor
def inject_csrf():
    return {"csrf_token": csrf_token}


# ---- 路由 ----

@bp.route("/login", methods=("GET", "POST"))
def login():
    if g.user is not None:
        return redirect(url_for("index"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_db().execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        if user is None or not check_password_hash(user["password_hash"], password):
            flash("帳號或密碼錯誤", "error")
            return render_template("login.html", username=username), 401
        session.clear()
        session["user_id"] = user["id"]
        nxt = request.args.get("next", "")
        # 只接受站內路徑，避免被導去外部網站
        if not nxt.startswith("/") or nxt.startswith(("//", "/\\")):
            nxt = url_for("index")
        return redirect(nxt)
    return render_template("login.html", username="")


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth.login"))
