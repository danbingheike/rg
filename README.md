# 中指期末demo：空間／物品預約借用模組

軟體工程學期專案（1151）中的「空間/物品預約借用模組」，單一模組的期末 demo。
使用者登入後選教室、看該間教室一週的借用狀況、預約時段與物品；管理員審核、註記借出與歸還。

詳細需求、設計與開發階段見 [規劃.md](規劃.md)；每次改了什麼見 [開發日誌/](開發日誌/README.md)。

## 技術

- 後端：Python Flask
- 資料庫：SQLite（Python 內建 `sqlite3`）
- 前端：Jinja 模板＋手寫 CSS＋原生 JavaScript
- 測試：pytest

## 快速開始

需要 Python 3.10 以上。

```bash
python -m venv .venv
.venv\Scripts\activate            # macOS / Linux：source .venv/bin/activate
pip install -r requirements.txt
python -m flask --app app run --debug
```

打開 <http://127.0.0.1:5000>。第一次啟動會自動在 `instance/rg.db` 建立資料庫與範例資料。

重建資料庫（範例預約會以「今天」為準重新排）：

```bash
python -m flask --app app init-db
```

### demo 帳號

| 帳號 | 密碼 | 角色 |
|---|---|---|
| `admin` | `admin123` | 管理員 |
| `user1`／`user2`／`user3` | `user123` | 一般使用者 |

僅供 demo，不可用於正式環境。

## 測試

```bash
python -m pytest                 # 全部（含瀏覽器實測）
python -m pytest --ignore=tests/test_e2e.py   # 只跑不開瀏覽器的部分
```

瀏覽器實測（`tests/test_e2e.py`）用 Playwright 開本機 Edge，需要另外 `pip install playwright`；
沒裝或沒有 Edge 時會自動略過。測試都用暫存資料庫，不會動到 `instance/rg.db`。

## 目錄結構

```
├─ app.py            Flask 進入點（create_app）
├─ db.py             資料庫連線、建表、範例資料、init-db 指令
├─ auth.py           登入登出、權限裝飾器、CSRF
├─ views.py          頁面路由
├─ api.py            給前端 fetch 的 JSON API（週格子、物品剩餘、建立預約）
├─ reservations.py   預約規則：時間、教室重疊、物品剩餘數量
├─ schema.sql        資料表定義
├─ templates/        Jinja 模板（base 為左側側欄版面）
├─ static/css/       手寫樣式
├─ static/js/        week.js 週格子與拖選、booking.js 預約抽屜
├─ tests/            pytest：test_auth、test_rules、test_booking、test_e2e（瀏覽器）
├─ requirements.txt
├─ 規劃.md           需求、與期末demo 的區隔、資料表、頁面、開發階段
└─ 開發日誌/         依月份記錄每次改動
```

## 開發規矩

- 每個階段拆成多個小 commit，階段完成並測過才 push 一次（階段表見 `規劃.md` 第七節）
- 做了什麼寫在 `開發日誌/`，不寫進 README
