(() => {
    document.querySelectorAll('main > .alert-success.alert-dismissible').forEach(alert => {
        setTimeout(() => {
            if (!alert.isConnected || !alert.classList.contains('show')) return;
            if (window.bootstrap?.Alert) window.bootstrap.Alert.getOrCreateInstance(alert).close();
            else alert.remove();
        }, 3000);
    });

    const copy = document.getElementById('copy');
    let resetCopy;
    copy?.addEventListener('click', async () => {
        const input = document.querySelector('.share input');
        try {
            await navigator.clipboard.writeText(input.value);
            const label = copy.querySelector('span');
            label.textContent = 'Tersalin';
            clearTimeout(resetCopy);
            resetCopy = setTimeout(() => { label.textContent = 'Salin link'; }, 2000);
        } catch {
            input.hidden = false;
            input.focus();
            input.select();
        }
    });

    for (const trigger of document.querySelectorAll('[data-dialog]')) {
        trigger.addEventListener('click', event => {
            event.preventDefault();
            trigger.closest('dialog')?.close();
            document.getElementById(trigger.dataset.dialog).showModal();
        });
    }
    for (const dialog of document.querySelectorAll('.school-home dialog')) {
        dialog.querySelector('.close').addEventListener('click', () => dialog.close());
        dialog.addEventListener('click', event => {
            if (event.target !== dialog) return;
            const box = dialog.getBoundingClientRect();
            if (event.clientX < box.left || event.clientX > box.right ||
                event.clientY < box.top || event.clientY > box.bottom) dialog.close();
        });
    }

    // Only the next same-tab navigation from this chooser may start a camera.
    for (const choice of document.querySelectorAll('[data-camera-start]')) {
        choice.addEventListener('click', event => {
            if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
            choice.closest('dialog').close();
            try {
                sessionStorage.setItem('aska.camera', JSON.stringify({path: choice.pathname, at: Date.now()}));
            } catch { /* The destination still has a manual camera button. */ }
        });
    }

    const preview = document.getElementById('preview');
    for (const photo of document.querySelectorAll('.photo')) {
        const image = photo.querySelector('img');
        const unavailable = () => {
            image.remove();
            photo.disabled = true;
        };
        image.addEventListener('error', unavailable);
        if (image.complete && !image.naturalWidth) unavailable();
        photo.addEventListener('click', () => {
            preview.querySelector('img').src = photo.dataset.url;
            preview.querySelector('h2').textContent = photo.querySelector('strong').textContent;
            const parts = [photo.querySelector('.caption span').textContent];
            const score = photo.querySelector('.score');
            if (score) parts.push('Rata-rata ' + score.textContent.trim());
            parts.push(photo.querySelector('.detail')?.textContent);
            preview.querySelector('p').textContent = parts.filter(Boolean).join(' · ');
            preview.showModal();
        });
    }
    const logo = document.querySelector('.logo img');
    if (logo) {
        logo.addEventListener('error', () => logo.remove());
        if (logo.complete && !logo.naturalWidth) logo.remove();
    }
})();
