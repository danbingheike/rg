// 管理員看板：卡片上直接核准／退件／借出／歸還，處理完卡片移到下一欄（不重新整理頁面）
(() => {
    const board = document.getElementById('board');
    if (!board) return;
    const csrf = document.querySelector('meta[name="csrf-token"]').content;
    const ENDED_LIMIT = Number(board.dataset.endedLimit) || 0; // 0 = 不裁（搜尋或看全部時）

    board.addEventListener('click', (e) => {
        const card = e.target.closest('.bcard');
        if (!card) return;
        const open = e.target.closest('[data-open]');
        if (open) return openDecide(card, open.dataset.open);
        if (e.target.closest('[data-close]')) return closeDecide(card);
        const go = e.target.closest('.decide-go');
        if (go) return act(card, go.dataset.action, card.querySelector('.decide textarea').value);
        const btn = e.target.closest('[data-action]');
        if (btn) act(card, btn.dataset.action, '');
    });

    board.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && e.target.matches('.decide textarea')) closeDecide(e.target.closest('.bcard'));
    });

    // 核准、退件先展開意見欄；退件一定要寫原因
    function openDecide(card, mode) {
        const box = card.querySelector('.decide');
        const go = box.querySelector('.decide-go');
        card.querySelector('.bcard-actions').hidden = true;
        box.hidden = false;
        box.querySelector('.decide-label').textContent =
            mode === 'reject' ? '退件原因（必填，申請人會看到）' : '審核意見（可不填，申請人會看到）';
        go.textContent = mode === 'reject' ? '確定退件' : '確定核准';
        go.className = `btn btn-small decide-go ${mode === 'reject' ? 'btn-danger' : 'btn-primary'}`;
        go.dataset.action = mode;
        showError(card, '');
        box.querySelector('textarea').focus();
    }

    function closeDecide(card) {
        card.querySelector('.decide').hidden = true;
        card.querySelector('.bcard-actions').hidden = false;
        showError(card, '');
    }

    function showError(card, message) {
        const box = card.querySelector('.bcard-error');
        box.textContent = message;
        box.hidden = !message;
    }

    async function act(card, action, note) {
        if (action === 'reject' && !note.trim()) {
            showError(card, '退件請寫原因，申請人才知道怎麼調整');
            return;
        }
        const buttons = card.querySelectorAll('button');
        buttons.forEach((b) => { b.disabled = true; });
        try {
            const res = await fetch(`/api/admin/reservations/${card.dataset.id}/${action}`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
                body: JSON.stringify({ note }),
            });
            const body = await res.json().catch(() => ({}));
            if (!res.ok) {
                showError(card, (body.errors || ['操作失敗，請重新整理再試'])[0]);
                buttons.forEach((b) => { b.disabled = false; });
                return;
            }
            moveCard(card, body);
            updateCounts(body.pending_count);
            toast(body.message);
        } catch {
            showError(card, '連線失敗，請確認網路後再試');
            buttons.forEach((b) => { b.disabled = false; });
        }
    }

    function moveCard(card, body) {
        const tpl = document.createElement('template');
        tpl.innerHTML = body.html.trim();
        const fresh = tpl.content.firstElementChild;
        const list = board.querySelector(`[data-col="${body.column}"] [data-list]`);
        card.remove();
        if (body.column === 'ended') {
            list.prepend(fresh); // 已結束：最新的在最上面
            const cards = list.querySelectorAll('.bcard');
            if (ENDED_LIMIT && cards.length > ENDED_LIMIT) cards[cards.length - 1].remove();
        } else {
            // 其他欄依日期時間排序插入
            const after = [...list.querySelectorAll('.bcard')].find((c) => c.dataset.sort > fresh.dataset.sort);
            list.insertBefore(fresh, after || list.querySelector('.bcol-empty'));
        }
        fresh.classList.add('is-moved');
        fresh.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }

    function updateCounts(pending) {
        board.querySelectorAll('.bcol').forEach((col) => {
            col.querySelector('[data-count]').textContent = col.querySelectorAll('.bcard').length;
        });
        // 側欄的待審核數字
        const badge = document.querySelector('.side-count');
        if (badge && pending === 0) badge.remove();
        else if (badge) badge.firstChild.nodeValue = pending;
    }

    function toast(message) {
        const t = document.createElement('div');
        t.className = 'toast';
        t.setAttribute('role', 'status');
        t.textContent = message;
        document.body.append(t);
        requestAnimationFrame(() => t.classList.add('is-in'));
        setTimeout(() => { t.classList.remove('is-in'); setTimeout(() => t.remove(), 300); }, 3200);
    }
})();
