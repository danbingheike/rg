"""中指期末demo：空間／物品預約借用模組 — Flask 進入點。

啟動：python -m flask --app app run --debug
"""
import os

from flask import Flask, g, redirect, request, url_for


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-only-change-me"),
        DATABASE=os.path.join(app.instance_path, "rg.db"),
    )
    if test_config:
        app.config.update(test_config)
    os.makedirs(app.instance_path, exist_ok=True)

    import db

    db.init_app(app)

    import api
    import auth
    import views

    app.register_blueprint(auth.bp)
    app.register_blueprint(views.bp)
    app.register_blueprint(api.bp)

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    def http_error(err):
        # /api/ 底下一律回 JSON，前端才能顯示原因
        if request.path.startswith("/api/"):
            return {"errors": [err.description]}, err.code
        return err

    @app.get("/")
    @auth.login_required
    def index():
        # 管理員先看看板，一般使用者先選教室
        if g.user["role"] == "admin":
            return redirect(url_for("main.board"))
        return redirect(url_for("main.rooms"))

    return app


if __name__ == "__main__":
    create_app().run(debug=True)
