// 預約教室：自己畫的週格子（不使用 FullCalendar）
(() => {
    const root = document.getElementById('week');
    if (!root) return;

    const WEEKDAYS = ['一', '二', '三', '四', '五', '六', '日'];
    const pad = (n) => String(n).padStart(2, '0');
    const toMin = (t) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));
    const toTime = (m) => `${pad(Math.floor(m / 60))}:${pad(m % 60)}`;
    const isoOf = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
    const addDays = (iso, n) => {
        const d = new Date(`${iso}T00:00`);
        d.setDate(d.getDate() + n);
        return isoOf(d);
    };
    const el = (tag, cls, text) => {
        const e = document.createElement(tag);
        if (cls) e.className = cls;
        if (text !== undefined) e.textContent = text;
        return e;
    };

    const state = { data: null, days: [], slots: 0, open: 0, step: 30, busy: new Set(), skew: 0 };
    // 伺服器的現在（電腦時鐘不準或測試固定時間時，「已過去」的判斷才會跟後端一致）
    const serverNow = () => new Date(Date.now() + state.skew);

    async function load() {
        const res = await fetch(`/api/rooms/${root.dataset.room}/week?start=${root.dataset.week}`);
        if (!res.ok) {
            root.replaceChildren(el('p', 'empty', '週格子載入失敗，請重新整理頁面。'));
            return;
        }
        state.data = await res.json();
        if (state.data.now) state.skew = new Date(state.data.now) - Date.now();
        state.open = toMin(state.data.open);
        state.step = state.data.slot_minutes;
        state.slots = (toMin(state.data.close) - state.open) / state.step;
        state.days = [...Array(7)].map((_, i) => addDays(state.data.start, i));
        render();
    }

    // 某一格是否已經過去（開始時間 <= 現在）
    function isPast(day, slot) {
        const now = serverNow();
        const today = isoOf(now);
        if (day !== today) return day < today;
        return state.open + slot * state.step <= now.getHours() * 60 + now.getMinutes();
    }

    function render() {
        const { days, slots } = state;
        const today = isoOf(serverNow());
        const grid = el('div', 'week-grid');
        grid.style.setProperty('--slots', slots);

        grid.append(el('div', 'wg-corner'));
        days.forEach((day, i) => {
            const head = el('div', 'wg-day' + (day === today ? ' is-today' : ''));
            head.style.gridColumn = i + 2;
            head.append(el('span', 'wg-dow', `週${WEEKDAYS[i]}`), el('span', 'wg-date', day.slice(5).replace('-', '/')));
            grid.append(head);
        });

        for (let s = 0; s < slots; s += 60 / state.step) {
            const label = el('div', 'wg-time', toTime(state.open + s * state.step));
            label.style.gridRow = `${s + 2} / span ${60 / state.step}`;
            grid.append(label);
        }

        // 已被佔用的格子
        state.busy = new Set();
        for (const r of state.data.reservations) {
            for (let m = toMin(r.start); m < toMin(r.end); m += state.step) {
                state.busy.add(`${r.day}|${(m - state.open) / state.step}`);
            }
        }

        days.forEach((day, d) => {
            for (let s = 0; s < slots; s++) {
                const cell = el('div', 'wg-cell');
                cell.style.gridColumn = d + 2;
                cell.style.gridRow = s + 2;
                cell.dataset.day = day;
                cell.dataset.slot = s;
                if (s % (60 / state.step) === 0) cell.classList.add('is-hour');
                if (isPast(day, s)) cell.classList.add('is-past');
                if (state.busy.has(`${day}|${s}`)) cell.classList.add('is-busy');
                grid.append(cell);
            }
        });

        for (const r of state.data.reservations) {
            const d = days.indexOf(r.day);
            if (d < 0) continue;
            const s0 = (toMin(r.start) - state.open) / state.step;
            const s1 = (toMin(r.end) - state.open) / state.step;
            const block = el('div', `wg-block st-${r.status}` + (r.mine ? ' is-mine' : ''));
            // 一小時以內的預約塊比較矮：一小時只留時間＋用途兩行，半小時擠成一行
            if (s1 - s0 <= 2) block.classList.add('is-short');
            if (s1 - s0 === 1) block.classList.add('is-tiny');
            block.style.gridColumn = d + 2;
            block.style.gridRow = `${s0 + 2} / ${s1 + 2}`;
            block.append(
                el('span', 'wg-block-time', `${r.start}–${r.end}`),
                el('strong', 'wg-block-title', r.purpose),
                el('span', 'wg-block-meta', [r.status_label, r.user, r.mine ? '我的' : null].filter(Boolean).join('・')),
            );
            // 滑鼠移上去看完整資訊（短的預約塊沒有空間顯示申請人和狀態）
            block.title = `${r.start}–${r.end} ${r.purpose}（${[r.status_label, r.user].filter(Boolean).join('・')}）`;
            block.dataset.id = r.id;
            grid.append(block);
        }

        const legend = el('div', 'wg-legend');
        [['pending', '待審核'], ['approved', '已核准'], ['checked_out', '借出中'], ['returned', '已歸還']]
            .forEach(([st, label]) => {
                const item = el('span', 'wg-legend-item');
                item.append(el('i', `wg-swatch st-${st}`), label);
                legend.append(item);
            });

        const parts = [grid, legend];
        // 這一週已經沒有能約的時段（例如週日晚上看本週）→ 提示去下一週
        const allPast = days.every((day) => isPast(day, slots - 1));
        if (allPast && root.dataset.nextUrl) {
            const tip = el('p', 'notice is-info');
            const link = el('a', '', '看下一週 →');
            link.href = root.dataset.nextUrl;
            tip.append('這一週的時段都已經過去了，不能再預約。', link);
            parts.unshift(tip);
        }
        root.replaceChildren(...parts);

        // 剛送出的預約：閃一下並捲到看得到的位置
        const params = new URLSearchParams(location.search);
        const fresh = params.get('new') && root.querySelector(`.wg-block[data-id="${params.get('new')}"]`);
        if (fresh) {
            fresh.classList.add('is-new');
            fresh.scrollIntoView({ block: 'center', behavior: 'smooth' });
            params.delete('new');
            history.replaceState(null, '', `${location.pathname}?${params}`);
        }
    }

    // ---- 拖選空白時段 → 通知預約抽屜 ----
    let drag = null;
    const blocked = (day, s) => s < 0 || s >= state.slots || state.busy.has(`${day}|${s}`) || isPast(day, s);
    const cellAt = (x, y) => document.elementFromPoint(x, y)?.closest('.wg-cell');

    function paint(day, lo, hi) {
        root.querySelectorAll('.wg-cell.is-sel').forEach((c) => c.classList.remove('is-sel'));
        if (day === null) return;
        root.querySelectorAll(`.wg-cell[data-day="${day}"]`).forEach((c) => {
            const s = Number(c.dataset.slot);
            if (s >= lo && s <= hi) c.classList.add('is-sel');
        });
    }

    root.addEventListener('pointerdown', (e) => {
        const cell = e.target.closest('.wg-cell');
        if (!cell || e.button !== 0) return;
        const s = Number(cell.dataset.slot);
        if (blocked(cell.dataset.day, s)) return;
        e.preventDefault();
        drag = { day: cell.dataset.day, a: s, b: s, moved: false };
        paint(drag.day, s, s);
    });

    document.addEventListener('pointermove', (e) => {
        if (!drag) return;
        const cell = cellAt(e.clientX, e.clientY);
        if (!cell || cell.dataset.day !== drag.day) return;
        const target = Number(cell.dataset.slot);
        // 從起點往目標延伸，碰到已被預約或已過去的格子就停
        const dir = target >= drag.a ? 1 : -1;
        let b = drag.a;
        while (b !== target && !blocked(drag.day, b + dir)) b += dir;
        if (b !== drag.b) drag.moved = true;
        drag.b = b;
        paint(drag.day, Math.min(drag.a, b), Math.max(drag.a, b));
    });

    document.addEventListener('pointerup', () => {
        if (!drag) return;
        let lo = Math.min(drag.a, drag.b);
        let hi = Math.max(drag.a, drag.b);
        // 只點一下：預設一小時（下一格可用的話）
        if (!drag.moved && lo === hi && !blocked(drag.day, hi + 1)) hi += 1;
        paint(drag.day, lo, hi);
        root.dispatchEvent(new CustomEvent('slot:selected', {
            bubbles: true,
            detail: {
                day: drag.day,
                start: toTime(state.open + lo * state.step),
                end: toTime(state.open + (hi + 1) * state.step),
            },
        }));
        drag = null;
    });

    // 手機上手指滑動會變成捲動頁面，瀏覽器送 pointercancel：放棄這次選取
    document.addEventListener('pointercancel', () => {
        if (!drag) return;
        drag = null;
        paint(null);
    });

    // 抽屜關掉時清掉選取
    document.addEventListener('drawer:closed', () => paint(null));

    window.WeekGrid = { load, state, toMin, toTime, isPast };
    load();
})();
