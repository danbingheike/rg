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
        requestAnimationFrame(() => drawer.classList.add('is-open'));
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
        const now = new Date();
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
    backdrop.addEventListener('click', close);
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

    form.addEventListener('submit', (e) => {
        e.preventDefault();
        showErrors(['送出功能下一步串接。']);
    });

    window.Booking = { open, close, setQty, showErrors };
})();
