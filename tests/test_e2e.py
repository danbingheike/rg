"""瀏覽器實測：用 Playwright 開本機 Edge，照使用者實際操作點一遍。

需要另外裝 playwright（不在 requirements.txt）：pip install playwright
沒裝或電腦沒有 Edge 時整個檔案自動略過。
"""
import re
import threading
from datetime import date, datetime, timedelta

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from werkzeug.serving import make_server  # noqa: E402

from app import create_app  # noqa: E402

PASSWORDS = {"admin": "admin123", "user1": "user123", "user2": "user123", "user3": "user123"}


def future(days):
    return (date.today() + timedelta(days=days)).isoformat()


@pytest.fixture(scope="module")
def base_url(tmp_path_factory):
    app = create_app({"DATABASE": str(tmp_path_factory.mktemp("e2e") / "e2e.db")})
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture(scope="module")
def morning_url(tmp_path_factory):
    """另一台伺服器：「現在」固定在今天早上 9 點，不管幾點跑都能測當天的借出、歸還。"""
    nine = datetime.combine(date.today(), datetime.min.time()).replace(hour=9)
    app = create_app({"DATABASE": str(tmp_path_factory.mktemp("e2e9") / "e2e.db"), "FIXED_NOW": nine})
    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def serve(db_path, fixed_now=None):
    config = {"DATABASE": str(db_path)}
    if fixed_now:
        config["FIXED_NOW"] = fixed_now
    server = make_server("127.0.0.1", 0, create_app(config), threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def fresh_url(tmp_path):
    """這個測試專用的伺服器（全新範例資料），會改到範例資料的測試用這個，不影響別的測試。"""
    server = serve(tmp_path / "fresh.db")
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture
def later_url(tmp_path):
    """「現在」是後天下午 1 點：範例裡明天已核准的讀書會已經過了時段、沒人來領。"""
    later = datetime.combine(date.today() + timedelta(days=2), datetime.min.time()).replace(hour=13)
    server = serve(tmp_path / "later.db", later)
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="msedge")
        except Exception as exc:  # 沒有 Edge
            pytest.skip(f"無法啟動 Edge：{exc}")
        yield b
        b.close()


@pytest.fixture
def page(browser, base_url):
    ctx = browser.new_context(viewport={"width": 1366, "height": 900})
    pg = ctx.new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.on("console", lambda m: m.type == "error" and "422" not in m.text and pg.errors.append(m.text))
    pg.base = base_url
    yield pg
    ctx.close()


def login(pg, username="user1"):
    pg.goto(pg.base + "/login")
    pg.fill("input[name=username]", username)
    pg.fill("input[name=password]", PASSWORDS[username])
    pg.click("button.btn-primary")
    pg.wait_for_url(re.compile(r"/(rooms|admin/board)"))


def goto_week(pg, room, day):
    pg.goto(f"{pg.base}/rooms?room={room}&week={day}")
    pg.wait_for_selector(".wg-cell")


def drag(pg, day, first, last):
    cells = pg.locator(f'.wg-cell[data-day="{day}"]')
    a, z = cells.nth(first).bounding_box(), cells.nth(last).bounding_box()
    pg.mouse.move(a["x"] + 10, a["y"] + 5)
    pg.mouse.down()
    pg.mouse.move(z["x"] + 10, z["y"] + 5, steps=6)
    pg.mouse.up()


def room_count(pg, code):
    text = pg.locator(".room-item", has_text=code).locator(".room-meta").inner_text()
    return int(re.search(r"本週 (\d+) 筆", text).group(1))


def book(pg, room, day, start, end, purpose):
    """用「＋ 預約這間」開抽屜預約，等新預約出現。"""
    goto_week(pg, room, day)
    pg.click("#openDrawer")
    pg.fill("input[name=day]", day)
    pg.dispatch_event("input[name=day]", "change")
    pg.select_option("select[name=start]", start)
    pg.select_option("select[name=end]", end)
    pg.fill("input[name=purpose]", purpose)
    pg.click("#bookSubmit")
    pg.wait_for_selector(".wg-block.is-new")


def new_page(browser, base_url, username):
    pg = browser.new_page(viewport={"width": 1500, "height": 900})
    pg.base = base_url
    login(pg, username)
    return pg


# ---- 使用者實際遇到的問題 ----

def test_default_week_always_has_bookable_slots(page):
    """週日晚上打開也不該整週都是斜線。"""
    login(page)
    page.wait_for_selector(".wg-cell")
    free = page.locator(".wg-cell:not(.is-past):not(.is-busy)").count()
    assert free > 0
    assert page.locator("text=這一週的時段都已經過去了").count() == 0
    assert page.errors == []


def test_past_week_shows_hint_with_link(page):
    login(page)
    goto_week(page, 1, "2026-01-05")  # 很久以前的一週
    hint = page.locator(".week .notice.is-info")
    assert "都已經過去了" in hint.inner_text()
    hint.locator("a").click()
    page.wait_for_url(re.compile(r"week=2026-01-12"))


def test_button_booking_jumps_to_that_week(page):
    """在本週按『預約這間』訂到別週：送出後要跳過去、看得到、筆數 +1。"""
    login(page)
    day = future(15)
    goto_week(page, 4, day)
    before = room_count(page, "M202")
    page.goto(f"{page.base}/rooms?room=4&week={future(-7)}")
    page.wait_for_selector(".wg-cell")
    page.click("#openDrawer")
    page.wait_for_selector("#drawer.is-open")
    page.fill("input[name=day]", day)
    page.dispatch_event("input[name=day]", "change")
    page.select_option("select[name=start]", "09:00")
    page.select_option("select[name=end]", "10:30")
    page.fill("input[name=purpose]", "跨週預約")
    page.click("#bookSubmit")
    page.wait_for_url(re.compile(rf"week={day}"))
    page.wait_for_selector(".wg-block.is-new")
    assert "跨週預約" in page.locator(".wg-block.is-new").inner_text()
    assert "已送出預約" in page.locator(".toast").inner_text()
    assert room_count(page, "M202") == before + 1
    assert "new=" not in page.url  # 重新整理不會再閃一次
    assert page.errors == []


def test_block_text_fits_for_short_bookings(page):
    """一小時、半小時的預約塊，文字不能擠出框外。"""
    login(page)
    day = future(19)
    for start, end, purpose in (("09:00", "10:00", "一小時的預約"), ("12:00", "12:30", "半小時"),
                                ("14:00", "17:00", "三小時的長時間預約")):
        goto_week(page, 5, day)
        page.click("#openDrawer")
        page.fill("input[name=day]", day)
        page.dispatch_event("input[name=day]", "change")
        page.select_option("select[name=start]", start)
        page.select_option("select[name=end]", end)
        page.fill("input[name=purpose]", purpose)
        page.click("#bookSubmit")
        page.wait_for_selector(".wg-block.is-new")
    # 每一行字（看得到的）都不能被壓扁：內容高度 > 顯示高度就是字疊在一起了
    overflow = page.eval_on_selector_all(
        ".wg-block > *",
        "els => els.filter(e => e.offsetParent && e.scrollHeight > e.clientHeight + 1)"
        ".map(e => e.parentElement.innerText)")
    assert overflow == []
    assert page.locator(".wg-block.is-tiny").count() == 1
    assert page.locator(".wg-block.is-short").count() == 2


# ---- 拖選與抽屜 ----

def test_drag_select_fills_drawer(page):
    login(page)
    day = future(16)
    goto_week(page, 3, day)
    drag(page, day, 2, 5)  # 09:00 ~ 10:30 那格 → 09:00–11:00
    page.wait_for_selector("#drawer.is-open")
    assert page.input_value("select[name=start]") == "09:00"
    assert page.input_value("select[name=end]") == "11:00"
    assert page.locator(".wg-cell.is-sel").count() == 4


def test_single_click_selects_one_hour(page):
    login(page)
    day = future(16)
    goto_week(page, 6, day)
    cell = page.locator(f'.wg-cell[data-day="{day}"]').nth(10).bounding_box()  # 13:00
    page.mouse.click(cell["x"] + 10, cell["y"] + 5)
    page.wait_for_selector("#drawer.is-open")
    assert (page.input_value("select[name=start]"), page.input_value("select[name=end]")) == ("13:00", "14:00")


def test_drag_stops_at_existing_booking_and_overlap_is_rejected(page):
    login(page)
    day = future(17)
    goto_week(page, 3, day)
    drag(page, day, 4, 7)  # 10:00–12:00
    page.wait_for_selector("#drawer.is-open")
    page.fill("input[name=purpose]", "先約的")
    page.click("#bookSubmit")
    page.wait_for_selector(".wg-block.is-new")

    # 從 09:00 往下拖過已預約的 10:00 → 停在 09:30–10:00
    drag(page, day, 2, 8)
    page.wait_for_selector("#drawer.is-open")
    assert page.input_value("select[name=end]") == "10:00"

    # 手動改成重疊的時間送出 → 顯示撞期
    page.select_option("select[name=end]", "11:00")
    page.fill("input[name=purpose]", "撞期")
    page.click("#bookSubmit")
    page.wait_for_selector("#bookErrors:not([hidden])")
    assert "已經有人預約" in page.locator("#bookErrors").inner_text()


def test_busy_and_past_cells_do_not_open_drawer(page):
    login(page)
    goto_week(page, 1, "2026-01-05")
    page.locator(".wg-cell.is-past").first.click()
    page.wait_for_timeout(300)
    assert page.locator("#drawer").is_hidden()


def test_empty_purpose_shows_error(page):
    login(page)
    page.wait_for_selector(".wg-cell")
    page.click("#openDrawer")
    page.click("#bookSubmit")
    assert "請填寫用途" in page.locator("#bookErrors").inner_text()


def test_drawer_closes_with_esc_backdrop_and_x(page):
    login(page)
    page.wait_for_selector(".wg-cell")
    for how in ("esc", "backdrop", "x"):
        page.click("#openDrawer")
        page.wait_for_selector("#drawer.is-open")
        if how == "esc":
            page.keyboard.press("Escape")
        elif how == "backdrop":
            page.mouse.click(300, 450)
        else:
            page.click("#drawerClose")
        page.wait_for_timeout(350)
        assert page.locator("#drawer").is_hidden(), how
        assert page.locator(".wg-cell.is-sel").count() == 0


def test_item_stepper_respects_remaining(page, browser, base_url):
    login(page)
    day = future(18)
    goto_week(page, 2, day)
    page.click("#openDrawer")
    page.fill("input[name=day]", day)
    page.dispatch_event("input[name=day]", "change")
    page.select_option("select[name=start]", "14:00")
    page.select_option("select[name=end]", "15:00")
    page.wait_for_timeout(300)
    laptop = page.locator('.item-row[data-id="3"]')
    plus = laptop.locator('[data-step="1"]')
    for _ in range(5):
        if plus.is_enabled():
            plus.click()
    assert laptop.locator(".step-qty").inner_text() == "3"  # 筆電只有 3 台
    assert plus.is_disabled()
    page.fill("input[name=purpose]", "借光筆電")
    page.click("#bookSubmit")
    page.wait_for_selector(".wg-block.is-new")

    # 同時段換一間教室：筆電顯示已借完，＋ 不能按
    goto_week(page, 1, day)
    page.click("#openDrawer")
    page.fill("input[name=day]", day)
    page.dispatch_event("input[name=day]", "change")
    page.select_option("select[name=start]", "14:00")
    page.select_option("select[name=end]", "15:00")
    page.wait_for_timeout(300)
    row = page.locator('.item-row[data-id="3"]')
    assert row.locator(".item-left").inner_text() == "已借完"
    assert row.locator('[data-step="1"]').is_disabled()


# ---- 權限與隱私 ----

def test_other_users_see_only_taken(page, browser, base_url):
    owner = new_page(browser, base_url, "user1")
    book(owner, 2, future(22), "13:00", "14:00", "隱私測試")
    owner.close()
    login(page, "user2")
    goto_week(page, 2, future(22))
    texts = page.locator(".wg-block").all_inner_texts()
    assert texts and all("隱私測試" not in t for t in texts)
    assert any("已被預約" in t for t in texts)


def test_admin_sees_who_booked(page, browser, base_url):
    owner = new_page(browser, base_url, "user1")
    book(owner, 2, future(23), "13:00", "15:00", "管理員看得到")
    book(owner, 2, future(23), "16:00", "17:00", "短的也要知道是誰")
    owner.close()
    login(page, "admin")
    goto_week(page, 2, future(23))
    texts = page.locator(".wg-block").all_inner_texts()
    assert any("管理員看得到" in t and "王小明" in t for t in texts)
    short = page.locator(".wg-block.is-short", has_text="短的也要知道是誰")
    assert "王小明" in short.get_attribute("title")


def test_logout(page):
    login(page)
    page.click(".side-logout")
    page.wait_for_url(re.compile(r"/login"))
    page.goto(page.base + "/rooms")
    assert "/login" in page.url


# ---- 我的借用 ----

def test_mine_cards_and_cancel(page):
    login(page, "user1")
    day = future(20)
    goto_week(page, 6, day)
    page.click("#openDrawer")
    page.fill("input[name=day]", day)
    page.dispatch_event("input[name=day]", "change")
    page.select_option("select[name=start]", "15:00")
    page.select_option("select[name=end]", "16:00")
    page.fill("input[name=purpose]", "要取消的預約")
    page.locator('.item-row[data-id="2"] [data-step="1"]').click()
    page.click("#bookSubmit")
    page.wait_for_selector(".wg-block.is-new")

    page.click("text=我的借用")
    card = page.locator(".rcard", has_text="要取消的預約")
    assert "待審核" in card.inner_text() and "投影筆 × 1" in card.inner_text()
    assert card.locator(".progress .is-done").count() == 1

    page.once("dialog", lambda d: d.dismiss())     # 按「取消」→ 不會取消
    card.locator("button", has_text="取消預約").click()
    assert page.locator(".rcard", has_text="要取消的預約").count() == 1

    page.once("dialog", lambda d: d.accept())
    card.locator("button", has_text="取消預約").click()
    page.wait_for_selector(".notice.is-ok")
    assert page.locator(".rcard", has_text="要取消的預約").count() == 0
    page.click(".chips a >> nth=1")
    assert "已取消" in page.locator(".rcard", has_text="要取消的預約").inner_text()
    assert page.errors == []


# ---- 管理員看板 ----

def col(page, key):
    return page.locator(f'.bcol[data-col="{key}"]')


def count(page, key):
    return int(col(page, key).locator("[data-count]").inner_text())


def test_board_full_flow_without_reload(page, browser, morning_url):
    """使用者預約 → 管理員核准 → 借出 → 歸還，卡片一路往右移，頁面不重新整理。"""
    page.base = morning_url
    login(page, "user2")
    day = date.today().isoformat()
    start, end = "10:00", "11:00"   # 伺服器的「現在」是今天 09:00
    goto_week(page, 6, day)
    page.click("#openDrawer")
    page.fill("input[name=day]", day)
    page.dispatch_event("input[name=day]", "change")
    page.select_option("select[name=start]", start)
    page.select_option("select[name=end]", end)
    page.fill("input[name=purpose]", "看板全流程")
    page.click("#bookSubmit")
    page.wait_for_selector(".wg-block.is-new")

    admin = browser.new_page(viewport={"width": 1500, "height": 900})
    admin.base = morning_url
    login(admin, "admin")
    card = lambda: admin.locator(".bcard", has_text="看板全流程")
    assert card().locator(".flag.is-today").count() == 1
    assert card().get_attribute("data-status") == "pending"
    admin.evaluate("window.__noReload = true")

    card().locator("[data-open=approve]").click()
    card().locator("textarea").fill("核准，請準時歸還")
    card().locator(".decide-go").click()
    admin.wait_for_selector('.bcol[data-col="approved"] .bcard:has-text("看板全流程")')
    card().locator("[data-action=checkout]").click()
    admin.wait_for_selector('.bcol[data-col="checked_out"] .bcard:has-text("看板全流程")')
    card().locator("[data-action=return]").click()
    admin.wait_for_selector('.bcol[data-col="ended"] .bcard:has-text("看板全流程")')
    assert admin.evaluate("window.__noReload") is True          # 全程沒重新整理
    assert "核准，請準時歸還" in card().inner_text()

    page.goto(page.base + "/mine?show=done")
    text = page.locator(".rcard", has_text="看板全流程").inner_text()
    assert "已歸還" in text and "核准，請準時歸還" in text
    assert page.locator(".rcard", has_text="看板全流程").locator(".progress .is-done").count() == 4
    admin.close()


def test_board_reject_needs_reason_and_updates_counts(page, browser, base_url):
    login(page, "user1")
    day = future(21)
    goto_week(page, 6, day)
    page.click("#openDrawer")
    page.fill("input[name=day]", day)
    page.dispatch_event("input[name=day]", "change")
    page.fill("input[name=purpose]", "會被退件")
    page.click("#bookSubmit")
    page.wait_for_selector(".wg-block.is-new")

    admin = browser.new_page(viewport={"width": 1500, "height": 900})
    admin.base = base_url
    login(admin, "admin")
    pending_before, ended_before = count(admin, "pending"), count(admin, "ended")
    badge_before = int(admin.locator(".side-count").inner_text().split()[0])
    card = admin.locator(".bcard", has_text="會被退件")

    card.locator("[data-open=reject]").click()
    card.locator(".decide-go").click()                      # 沒寫原因
    assert "退件請寫原因" in card.locator(".bcard-error").inner_text()
    card.locator("[data-close]").click()
    assert card.locator(".decide").is_hidden()

    card.locator("[data-open=reject]").click()
    card.locator("textarea").fill("該時段要辦活動")
    card.locator(".decide-go").click()
    admin.wait_for_selector('.bcol[data-col="ended"] .bcard:has-text("會被退件")')
    assert count(admin, "pending") == pending_before - 1
    assert count(admin, "ended") == ended_before + 1
    assert int(admin.locator(".side-count").inner_text().split()[0]) == badge_before - 1
    assert "已退件" in admin.locator(".toast").inner_text()
    admin.close()

    page.goto(page.base + "/mine?show=done")
    assert "該時段要辦活動" in page.locator(".rcard", has_text="會被退件").inner_text()
    # 退件後時段釋出，別人可以約
    page.goto(f"{page.base}/rooms?room=6&week={day}")
    page.wait_for_selector(".wg-cell")
    assert page.locator(".wg-block", has_text="會被退件").count() == 0


def test_board_stale_card_shows_error(browser, base_url):
    """兩個管理員分頁同時處理同一張卡片：後按的要看到錯誤，不會重複處理。"""
    user = new_page(browser, base_url, "user3")
    title = "兩個管理員搶著審"
    book(user, 2, future(24), "10:00", "11:00", title)
    user.close()
    a1, a2 = new_page(browser, base_url, "admin"), new_page(browser, base_url, "admin")
    target = a1.locator(".bcard", has_text=title)
    target.locator("[data-open=approve]").click()
    target.locator(".decide-go").click()
    a1.wait_for_selector(f'.bcol[data-col="approved"] .bcard:has-text("{title}")')

    stale = a2.locator(".bcard", has_text=title)
    stale.locator("[data-open=approve]").click()
    stale.locator(".decide-go").click()
    a2.wait_for_selector(".bcard-error:not([hidden])")
    assert "目前是「已核准」" in stale.locator(".bcard-error").inner_text()
    a1.close(); a2.close()


def test_user_cannot_see_board(page):
    login(page, "user1")
    assert page.locator("text=借用看板").count() == 0
    resp = page.goto(page.base + "/admin/board")
    assert resp.status == 403


def test_board_search(browser, base_url):
    admin = browser.new_page(viewport={"width": 1500, "height": 900})
    admin.base = base_url
    login(admin, "admin")
    admin.fill(".board-search input", "王小明")
    admin.press(".board-search input", "Enter")
    admin.wait_for_url(re.compile(r"q="))
    names = admin.locator(".bcard .bcard-who").all_inner_texts()
    assert names and all("王小明" in n for n in names)
    assert "找到" in admin.locator(".board-found").inner_text()
    admin.click("text=清除")
    admin.wait_for_url(re.compile(r"/admin/board$"))
    assert admin.locator(".board-found").count() == 0
    admin.close()


# ---- 手機 ----

@pytest.fixture
def phone(browser, base_url):
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
    pg = ctx.new_page()
    pg.base = base_url
    yield pg
    ctx.close()


def test_phone_tap_opens_drawer_and_it_stays_open(phone):
    """手機點一下格子：抽屜要打開，而且不能被補發的 click 立刻關掉。"""
    login(phone, "user2")
    phone.wait_for_selector(".wg-cell")
    cell = phone.locator(".wg-cell:not(.is-past):not(.is-busy)").nth(30)
    cell.scroll_into_view_if_needed()
    box = cell.bounding_box()
    phone.touchscreen.tap(box["x"] + 5, box["y"] + 5)
    phone.wait_for_timeout(600)
    assert phone.locator("#drawer.is-open").count() == 1
    start, end = phone.input_value("select[name=start]"), phone.input_value("select[name=end]")
    assert start < end
    phone.locator("#drawerBackdrop").dispatch_event("pointerdown")
    phone.wait_for_timeout(350)
    assert phone.locator("#drawer").is_hidden()


def test_phone_pages_fit_screen(phone):
    """手機上不會整頁左右捲；看板一欄一欄往下排。"""
    login(phone, "admin")
    phone.wait_for_selector(".bcol")
    assert phone.evaluate("document.documentElement.scrollWidth") <= 390
    for col in phone.locator(".bcol").all():
        b = col.bounding_box()
        assert b["x"] >= 0 and b["x"] + b["width"] <= 390
    for path in ("/rooms", "/mine"):
        phone.goto(phone.base + path)
        assert phone.evaluate("document.documentElement.scrollWidth") <= 390, path


# ---- 階段 6：流程漏洞 ----

def test_noshow_closes_stuck_approved_card(browser, later_url):
    """已核准但時段過了沒人來領：卡片不再卡在「待領用」，按「未領用結案」移到已結束。"""
    admin = new_page(browser, later_url, "admin")
    card = admin.locator(".bcard", has_text="程式設計讀書會")
    assert "未領用" in card.locator(".flag").inner_text()
    assert card.locator("[data-action=checkout]").count() == 0
    before = count(admin, "approved")
    card.locator("[data-action=noshow]").click()
    admin.wait_for_selector('.bcol[data-col="ended"] .bcard:has-text("程式設計讀書會")')
    assert count(admin, "approved") == before - 1
    text = card.inner_text()
    assert "未領用" in text and "結案・管理員" in text
    admin.close()

    user = new_page(browser, later_url, "user1")
    user.goto(later_url + "/mine?show=done")
    progress = user.locator(".rcard", has_text="程式設計讀書會").locator(".progress")
    assert progress.locator("li").all_inner_texts()[-1].startswith("未領用")
    user.close()


def test_week_grid_follows_server_time(browser, later_url):
    """伺服器的「現在」是後天：週格子裡今天、明天都算已過去，日期欄最早只能選後天。"""
    user = new_page(browser, later_url, "user2")
    today, day_after = date.today().isoformat(), future(2)
    goto_week(user, 2, today)
    assert user.locator(f'.wg-cell[data-day="{today}"]:not(.is-past)').count() == 0
    if user.locator(f'.wg-cell[data-day="{day_after}"]').count():   # 後天跟今天同一週才看得到
        assert user.locator(f'.wg-cell[data-day="{day_after}"]:not(.is-past)').count() > 0
    assert user.locator("input[name=day]").get_attribute("min") == day_after
    user.close()


def test_user_cancels_approved_booking(browser, fresh_url):
    """臨時不用了：已核准、還沒開始的預約可以在我的借用取消，時段釋出。"""
    user = new_page(browser, fresh_url, "user1")
    user.goto(fresh_url + "/mine")
    card = user.locator(".rcard", has_text="程式設計讀書會")
    assert "已核准" in card.inner_text()
    user.once("dialog", lambda d: d.accept())
    card.locator("button", has_text="取消預約").click()
    user.wait_for_selector(".notice.is-ok")
    assert user.locator(".rcard", has_text="程式設計讀書會").count() == 0
    user.goto(fresh_url + "/mine?show=done")
    steps = user.locator(".rcard", has_text="程式設計讀書會").locator(".progress li").all_inner_texts()
    assert [s.split()[0] for s in steps] == ["申請", "核准", "已取消"]
    user.close()


def test_board_shows_who_checked_out_and_returned(browser, morning_url):
    admin = new_page(browser, morning_url, "admin")
    card = admin.locator(".bcard", has_text="社團幹部會議")       # 範例：今天借出中
    assert "借出" in card.locator(".bcard-handled").inner_text()
    assert "管理員" in card.locator(".bcard-handled").inner_text()
    admin.close()
