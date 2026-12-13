"""中指期末demo：空間／物品預約借用模組 — Flask 進入點。

啟動：python -m flask --app app run --debug
"""
import os

from flask import Flask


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

    @app.get("/")
    def index():
        return "空間／物品預約借用模組：開發中"

    return app


if __name__ == "__main__":
    create_app().run(debug=True)
