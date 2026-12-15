// 預約教室：右側滑出的預約抽屜
(() => {
    const drawer = document.getElementById('drawer');
    if (!drawer) return;

    const backdrop = document.getElementById('drawerBackdrop');
    const form = document.getElementById('bookForm');
    const when = document.getElementById('drawerWhen');
    const errorsBox = document.getElementById('bookErrors');
    const WEEKDAYS = ['日', '一', '二', '三', '四', '五', '六'];
    let lastFocus = null;
    let hideTimer = null;
    // 預設時段用伺服器的「現在」，跟週格子、後端檢查一致
    const skew = drawer.dataset.now ? new Date(drawer.dataset.now) - Date.now() : 0;

    function describe() {
        const { day, start, end } = form.elements;
        if (!day.value) { when.textContent = ''; return; }
        const d = new Date(`${day.value}T00:00`);
        when.replaceChildren();
        const big = document.createElement('strong');
        big.textContent = `${d.getMonth() + 1}/${d.getDate()}（${WEEKDAYS[d.getDay()]}）`;
        const small = document.createElement('span');
        small.textContent = `${start.value} – ${end.value}`;
        when.append(big, small);
    }

    function setQty(row, qty) {
        const max = Number(row.dataset.max);
        qty = Math.max(0, Math.min(qty, max));
        row.querySelector('.step-qty').value = qty;
        row.querySelector('[data-step="-1"]').disabled = qty <= 0;
        row.querySelector('[data-step="1"]').disabled = qty >= max;
        row.classList.toggle('is-picked', qty > 0);
    }

    function showErrors(list) {
        errorsBox.hidden = !list.length;
        errorsBox.replaceChildren(...list.map((msg) => {
            const p = document.createElement('div');
            p.textContent = msg;
            return p;
        }));
    }

    function open({ day, start, end }) {
        clearTimeout(hideTimer);
        lastFocus = document.activeElement;
        form.elements.day.value = day;
        form.elements.start.value = start;
        form.elements.end.value = end;
        showErrors([]);
        describe();
        drawer.hidden = false;
        backdrop.hidden = false;
        void drawer.offsetWidth; // 先讓瀏覽器排版，滑入動畫才會出現
        drawer.classList.add('is-open');
        form.elements.purpose.focus();
    }

    function close() {
        drawer.classList.remove('is-open');
        backdrop.hidden = true;
        hideTimer = setTimeout(() => { drawer.hidden = true; }, 200);
        document.dispatchEvent(new CustomEvent('drawer:closed'));
        if (lastFocus) lastFocus.focus();
    }

    // 預設時段：今天下一個整點起一小時；太晚就明天 09:00
    function nextSlot() {
        const now = new Date(Date.now() + skew);
        let h = now.getHours() + 1;
        const d = new Date(now);
        if (h < 8) h = 8;
        if (h > 21) { d.setDate(d.getDate() + 1); h = 9; }
        const pad = (n) => String(n).padStart(2, '0');
        const iso = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
        return { day: iso, start: `${pad(h)}:00`, end: `${pad(h + 1)}:00` };
    }

    document.addEventListener('slot:selected', (e) => open(e.detail));
    document.getElementById('openDrawer')?.addEventListener('click', () => open(nextSlot()));
    document.getElementById('drawerClose').addEventListener('click', close);
    // 用 pointerdown：手機點格子後瀏覽器會補發一個 click，落在剛出現的遮罩上會把抽屜立刻關掉
    backdrop.addEventListener('pointerdown', close);
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && !drawer.hidden) close();
    });

    form.addEventListener('change', describe);
    form.querySelectorAll('.item-row').forEach((row) => setQty(row, 0));
    form.addEventListener('click', (e) => {
        const btn = e.target.closest('.step-btn');
        if (!btn) return;
        const row = btn.closest('.item-row');
        setQty(row, Number(row.querySelector('.step-qty').value) + Number(btn.dataset.step));
    });

    // ---- 物品剩餘數量：日期或時間一改就重抓 ----
    let availSeq = 0;
    async function refreshItems() {
        const { day, start, end } = form.elements;
        if (!day.value || start.value >= end.value) return;
        const seq = ++availSeq;
        const q = new URLSearchParams({ day: day.value, start: start.value, end: end.value });
        const res = await fetch(`/api/availability?${q}`);
        if (!res.ok || seq !== availSeq) return;
        const { items } = await res.json();
        for (const it of items) {
            const row = form.querySelector(`.item-row[data-id="${it.id}"]`);
            if (!row) continue;
            const left = Math.max(it.remaining, 0);
            row.dataset.max = left;
            row.querySelector('.item-left').textContent = left ? `剩 ${left}` : '已借完';
            row.classList.toggle('is-out', left === 0);
            setQty(row, Number(row.querySelector('.step-qty').value));
        }
    }
    form.addEventListener('change', (e) => {
        if (['day', 'start', 'end'].includes(e.target.name)) refreshItems();
    });
    document.addEventListener('slot:selected', refreshItems);
    document.getElementById('openDrawer')?.addEventListener('click', refreshItems);

    // ---- 送出 ----
    const csrf = document.querySelector('meta[name="csrf-token"]').content;
    const submitBtn = document.getElementById('bookSubmit');

    form.addEventListener('submit', async (e) => {
        e.preventDefault();
        const f = form.elements;
        const errors = [];
        if (!f.purpose.value.trim()) errors.push('請填寫用途');
        if (f.start.value >= f.end.value) errors.push('結束時間要晚於開始時間');
        if (errors.length) { showErrors(errors); return; }

        const items = {};
        form.querySelectorAll('.item-row').forEach((row) => {
            const qty = Number(row.querySelector('.step-qty').value);
            if (qty > 0) items[row.dataset.id] = qty;
        });

        submitBtn.disabled = true;
        try {
            const res = await fetch('/api/reservations', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
                body: JSON.stringify({
                    room_id: f.room_id.value, day: f.day.value, start: f.start.value,
                    end: f.end.value, purpose: f.purpose.value.trim(), items,
                }),
            });
            const body = await res.json().catch(() => ({}));
            if (!res.ok) {
                showErrors(body.errors || [body.error || '送出失敗，請稍後再試']);
                return;
            }
            // 跳到這筆預約所在的那一週，週格子和左邊教室筆數都會是最新的
            sessionStorage.setItem('toast', body.message);
            const q = new URLSearchParams({ room: f.room_id.value, week: f.day.value, new: body.id });
            location.assign(`${location.pathname}?${q}`);
        } catch {
            showErrors(['連線失敗，請確認網路後再試']);
        } finally {
            submitBtn.disabled = false;
        }
    });

    function toast(message) {
        const t = document.createElement('div');
        t.className = 'toast';
        t.setAttribute('role', 'status');
        t.textContent = message;
        document.body.append(t);
        requestAnimationFrame(() => t.classList.add('is-in'));
        setTimeout(() => { t.classList.remove('is-in'); setTimeout(() => t.remove(), 300); }, 3200);
    }

    // 上一頁送出後留下的提示
    const pending = sessionStorage.getItem('toast');
    if (pending) {
        sessionStorage.removeItem('toast');
        toast(pending);
    }

    window.Booking = { open, close, setQty, showErrors, toast };
})();
