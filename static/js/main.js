(function () {
    'use strict';

    // ── 1. Masonry Layout ─────────────────────────────────────────────────────
    var grid = document.querySelector('.masonry-grid');
    if (grid && typeof Masonry !== 'undefined' && typeof imagesLoaded !== 'undefined') {
        var msnry = new Masonry(grid, {
            itemSelector: '.masonry-item',
            columnWidth: '.masonry-item',
            percentPosition: true,
            transitionDuration: '0.3s'
        });

        imagesLoaded(grid).on('progress', function () {
            msnry.layout();
        });
    }

    // ── 2. Copy-to-Clipboard ───────────────────────────────────────────────────
    var toast = document.getElementById('toast');
    var toastTimeout;

    function showToast(msg) {
        if (!toast) return;
        toast.textContent = msg || '已复制!';
        toast.classList.add('show');
        clearTimeout(toastTimeout);
        toastTimeout = setTimeout(function () {
            toast.classList.remove('show');
        }, 3000);
    }

    document.querySelectorAll('.copy-btn').forEach(function (btn) {
        btn.addEventListener('click', function (e) {
            e.stopPropagation();
            var promptText = btn.getAttribute('data-prompt');
            if (!promptText) return;

            navigator.clipboard.writeText(promptText).then(function () {
                showToast('已复制!');
                var originalHTML = btn.innerHTML;
                btn.innerHTML = '<i class="ph ph-check"></i> 已复制!';
                btn.style.background = '#10b981';
                btn.style.borderColor = '#10b981';
                btn.style.color = '#fff';
                setTimeout(function () {
                    btn.innerHTML = originalHTML;
                    btn.style.background = '';
                    btn.style.borderColor = '';
                    btn.style.color = '';
                }, 2000);
            }).catch(function () {
                showToast('复制失败，请手动复制');
            });
        });
    });

    // ── 3. Theme Toggle ───────────────────────────────────────────────────────
    var STORAGE_KEY = 'ctw-theme';
    var body = document.body;

    function applyTheme(theme) {
        body.setAttribute('data-theme', theme);
        try {
            localStorage.setItem(STORAGE_KEY, theme);
        } catch (e) { /* ignore */ }
    }

    function toggleTheme() {
        var current = body.getAttribute('data-theme') || 'dark';
        applyTheme(current === 'dark' ? 'light' : 'dark');
    }

    // Restore saved preference
    try {
        var saved = localStorage.getItem(STORAGE_KEY);
        if (saved) applyTheme(saved);
    } catch (e) { /* ignore */ }

    // Expose toggle globally for <button onclick="toggleTheme()"> in templates
    window.toggleTheme = toggleTheme;

})();
