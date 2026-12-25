(() => {
    const dialog = document.getElementById('school-search');
    if (!dialog) return;
    const trigger = document.getElementById('open-school-search');
    const input = dialog.querySelector('input');
    const filter = dialog.querySelector('select');
    const status = dialog.querySelector('[role=status]');
    const results = dialog.querySelector('.search-results');
    const more = dialog.querySelector('.search-footer button');
    const icons = {
        Menu: 'grid', PANBERSS: 'building', 'Buku Tamu': 'person-vcard',
        Hospitality: 'house-heart', Adiwiyata: 'tree', Laporan: 'file-earmark-text',
        MONEV: 'cash-coin', TOA: 'megaphone'
    };
    let timer, controller, page, openFirst = false;

    const hint = trigger.querySelector('.search-hint');
    const suggestion = dialog.querySelector('.search-suggestion');
    const suggestions = [
        hint.textContent, 'Tindak lanjut PANBERSS', 'Ulasan tamu umum', 'Riwayat laporan',
        'Try Out / TOA', 'Pengelolaan sampah', 'MONEV BOS/BOP', 'Riwayat kunjungan',
        'Tamu bulan ini', 'Nilai ruangan di bawah 80', 'Kegiatan perlu revisi', 'Realisasi BOS tahun ini',
        'Salin link Buku Tamu', 'Unduh QR'
    ];
    const rotate = matchMedia('(min-width: 992px) and (prefers-reduced-motion: no-preference)');
    let index = 0;
    let rotation;
    function scheduleRotation() {
        clearInterval(rotation);
        if (!rotate.matches || document.hidden || dialog.open) return;
        rotation = setInterval(() => {
            if (trigger.matches(':hover, :focus-visible')) return;
            index = (index + 1) % suggestions.length;
            hint.textContent = suggestions[index];
            hint.animate([
                { opacity: 0, transform: 'translateY(65%)' },
                { opacity: 1, transform: 'translateY(0)' }
            ], { duration: 300, easing: 'ease-out' });
        }, 3500);
    }
    rotate.addEventListener('change', scheduleRotation);
    document.addEventListener('visibilitychange', scheduleRotation);
    dialog.addEventListener('close', scheduleRotation);
    scheduleRotation();

    suggestion.addEventListener('click', () => {
        input.value = suggestions[index];
        input.focus();
        refresh();
    });

    const body = dialog.querySelector('.search-body');
    const answer = dialog.querySelector('.search-answer');
    const discover = dialog.querySelector('.search-discover');
    const personal = dialog.querySelector('.search-personal');
    const frequent = dialog.querySelector('.search-frequent');
    const apps = [...document.querySelectorAll('#mini-app .app')];
    const storageKey = 'aska.school.search';
    const owner = dialog.dataset.owner;
    const memory = { owner, recent: [], counts: {} };
    // A new login, school or account must never inherit the last user's suggestions.
    try {
        const saved = JSON.parse(sessionStorage.getItem(storageKey));
        if (owner && saved?.owner === owner && Array.isArray(saved.recent)) {
            memory.recent = saved.recent.filter(q => typeof q === 'string').slice(0, 5);
            memory.counts = saved.counts || {};
        } else {
            sessionStorage.removeItem(storageKey);
        }
    } catch { /* Private browsing can disable storage. */ }

    function remember(query, service) {
        if (!owner) return;
        if (query) memory.recent = [query, ...memory.recent.filter(q => q !== query)].slice(0, 5);
        if (service) memory.counts[service] = (Number(memory.counts[service]) || 0) + 1;
        try { sessionStorage.setItem(storageKey, JSON.stringify(memory)); } catch { /* Use memory only. */ }
    }

    function appGroup(app) {
        const title = app.textContent.trim();
        return title.startsWith('MONEV') ? 'MONEV' : title.includes('TOA') ? 'TOA' : title;
    }
    apps.forEach(app => app.addEventListener('click', () => remember('', appGroup(app))));

    function ask(query) {
        input.value = query;
        filter.value = '';
        input.focus();
        refresh();
    }

    function chip(label, action, icon) {
        const button = document.createElement('button');
        button.type = 'button';
        const glyph = document.createElement('i');
        glyph.className = 'bi bi-' + icon;
        glyph.setAttribute('aria-hidden', 'true');
        button.append(glyph, label);
        button.addEventListener('click', action);
        return button;
    }

    function showDiscovery() {
        suggestion.querySelector('span').textContent = 'Coba cari “' + suggestions[index] + '”';
        const examples = ['Tamu bulan ini', 'Nilai ruangan < 80', 'Kegiatan perlu revisi', 'Realisasi BOS tahun ini'];

        discover.querySelector('.search-examples').replaceChildren(...examples.map(
            q => chip(q, () => ask(q), 'search')
        ));
        personal.hidden = !memory.recent.length && !Object.keys(memory.counts).length;
        personal.querySelector('.search-history').replaceChildren(...memory.recent.map(
            q => chip(q, () => ask(q), 'clock-history')
        ));
        const count = app => memory.counts[appGroup(app)] || 0;
        const favorites = apps.filter(app => count(app) >= 2).sort((a, b) => count(b) - count(a)).slice(0, 3);
        frequent.hidden = !favorites.length;
        frequent.querySelector('.search-chips').replaceChildren(...favorites.map(
            app => chip(app.textContent.trim(), () => { dialog.close(); app.click(); }, 'arrow-up-right')
        ));
    }

    personal.querySelector('button').addEventListener('click', () => {
        memory.recent = [];
        memory.counts = {};
        remember('');
        showDiscovery();
        input.focus();
    });

    function showAnswer(summary) {
        answer.hidden = !summary;
        if (!summary) return;
        answer.querySelector('small').textContent = summary.group;
        answer.querySelector('strong').textContent = summary.title;
        answer.querySelector('p').textContent = summary.detail;
        const details = answer.querySelector('details');
        details.hidden = !summary.breakdown?.length;
        details.open = false;
        answer.querySelector('.search-periods').replaceChildren(...(summary.breakdown || []).map(row => {
            const link = document.createElement('a');
            link.href = row.href;
            link.addEventListener('click', () => remember(input.value.trim(), summary.group));
            const amount = document.createElement('b');
            amount.textContent = row.amount + ' ↗';
            link.append(row.label + ' · ' + row.count + ' kegiatan', amount);
            return link;
        }));
    }

    function resultLink(item) {
        const download = ['png', 'pdf'].includes(item.action);
        const button = item.action && !download;
        const link = document.createElement(button ? 'button' : 'a');
        if (button) link.type = 'button';
        else if (download) {
            link.href = dialog.dataset[item.action];
            link.download = '';
        } else link.href = item.href;
        link.addEventListener('click', () => {
            remember(input.value.trim(), item.group);
            if (item.action === 'copy') {
                dialog.close();
                document.getElementById('copy')?.click();
            } else if (item.action === 'qr') {
                dialog.close();
                document.getElementById('qr')?.showModal();
            }
        });
        if (item.is_page) link.classList.add('search-page');
        const actionIcons = { copy: 'copy', png: 'download', pdf: 'file-pdf', qr: 'qr-code' };
        const icon = document.createElement('i');
        icon.className = 'bi bi-' + (actionIcons[item.action] || icons[item.group]);
        icon.setAttribute('aria-hidden', 'true');
        if (item.thumb) {
            const photo = document.createElement('img');
            photo.alt = '';
            photo.loading = 'lazy';
            photo.addEventListener('error', () => photo.replaceWith(icon), {once: true});
            photo.src = item.thumb;
            link.append(photo);
        } else link.append(icon);
        const label = document.createElement('span');
        label.textContent = item.title;
        if (item.detail || item.is_page) {
            const detail = document.createElement('small');
            detail.textContent = item.is_page ? 'Buka halaman' : item.detail;
            label.append(detail);
        }
        const badge = document.createElement('b');
        badge.textContent = item.group;
        link.append(label, badge);
        return link;
    }

    async function search(nextPage) {
        controller = new AbortController();
        const { signal } = controller;
        const q = input.value.trim();
        const scope = filter.value;
        more.disabled = true;
        status.textContent = 'Mencari…';
        try {
            const response = await fetch(dialog.dataset.url, {
                method: 'POST', signal,
                headers: { Accept: 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
                body: new URLSearchParams({ q, scope, page: nextPage })
            });
            if (!response.ok || response.redirected) throw new Error();
            const data = await response.json();
            if (signal.aborted) return;
            if (nextPage === 1) showAnswer(data.answer);
            const links = data.items.map(resultLink);
            results.append(...links);
            if (openFirst && nextPage === 1 && dialog.open) {
                openFirst = false;
                links[0]?.click();
            }
            page = nextPage;
            if (page > 1) links[0]?.focus();
            more.hidden = results.childElementCount >= data.total;
            let message = data.total ? data.total + ' hasil' : 'Tidak ada hasil. Coba kata lain.';
            if (!scope && q.length < 2) message = q ? 'Ketik minimal 2 karakter untuk mencari data' : 'Pintasan';
            if (data.unavailable.length) message += ' · Belum tersedia: ' + data.unavailable.join(', ');
            if (!data.total && data.answer) message = 'Tidak ada data yang cocok';
            status.textContent = data.message || message;
        } catch {
            if (!signal.aborted) status.textContent = 'Gagal mencari. Coba lagi atau muat ulang halaman.';
        } finally {
            if (!signal.aborted) more.disabled = false;
        }
    }

    function cancel() {
        openFirst = false;
        clearTimeout(timer);
        controller?.abort();
    }

    function refresh(delay = 0) {
        cancel();
        showAnswer(null);
        discover.hidden = Boolean(input.value.trim() || filter.value);
        if (!discover.hidden) showDiscovery();
        body.scrollTop = 0;
        results.replaceChildren();
        more.hidden = true;
        status.textContent = 'Mencari…';
        timer = setTimeout(() => {
            timer = null;
            search(1);
        }, delay);
    }

    function open() {
        if (!dialog.open) {
            dialog.showModal();
            scheduleRotation();
            refresh();
        }
        input.select();
        input.focus();
    }

    trigger.title = 'Cari (Ctrl/⌘ + K atau /)';
    trigger.addEventListener('click', open);
    dialog.addEventListener('close', () => {
        cancel();
        if (!answer.hidden) remember(input.value.trim());
        input.value = '';
        filter.value = '';
        results.replaceChildren();
        showAnswer(null);
    });
    input.addEventListener('input', () => refresh(220));
    filter.addEventListener('change', () => refresh());
    more.addEventListener('click', () => search(page + 1));
    document.addEventListener('keydown', event => {
        const shortcut = (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k';
        const slash = event.key === '/' && !event.target.closest('input, textarea, select, [contenteditable]');
        if (!(shortcut || slash) || document.querySelector('dialog[open]:not(#school-search), .modal.show')) return;
        event.preventDefault();
        open();
    });
    dialog.addEventListener('keydown', event => {
        const current = event.target;
        if (current !== input && !results.contains(current)) return;
        if (event.key === 'Enter' && current === input) {
            event.preventDefault();
            if (results.firstElementChild) results.firstElementChild.click();
            else if (more.disabled || timer) openFirst = true;
        } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault();
            if (current === input) {
                (event.key === 'ArrowDown' ? results.firstElementChild : results.lastElementChild)?.focus();
            } else if (event.key === 'ArrowUp') {
                (current.previousElementSibling || input).focus();
            } else {
                (current.nextElementSibling || (more.hidden ? input : more)).focus();
            }
        }
    });
})();
