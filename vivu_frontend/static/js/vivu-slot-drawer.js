/**
 * Vi Vu — Context-Aware Slot Replacement Slide-Over Drawer
 * Pure Vanilla JS, DESIGN.md tokens, zero emojis.
 */
(function () {
    const DRAWER_ID = 'vivu-slot-drawer';
    let lastTriggerEl = null;
    let activeOptions = null;

    function esc(text) {
        const div = document.createElement('div');
        div.textContent = text == null ? '' : String(text);
        return div.innerHTML;
    }

    function getCookie(name) {
        const match = document.cookie.match(new RegExp('(?:^|; )' + name + '=([^;]*)'));
        return match ? decodeURIComponent(match[1]) : '';
    }

    function ensureDrawerDom() {
        let root = document.getElementById(DRAWER_ID);
        if (root) return root;

        root = document.createElement('div');
        root.id = DRAWER_ID;
        root.className = 'vivu-drawer-backdrop';
        root.hidden = true;
        root.setAttribute('role', 'dialog');
        root.setAttribute('aria-modal', 'true');
        root.setAttribute('aria-labelledby', 'vivu-drawer-title');
        root.innerHTML = `
            <div class="vivu-drawer-panel">
                <header class="vivu-drawer-header">
                    <div class="min-w-0">
                        <p id="vivu-drawer-kicker" class="vivu-drawer-kicker">Đổi điểm dừng</p>
                        <h2 id="vivu-drawer-title" class="vivu-drawer-title">Gợi ý thay thế phù hợp</h2>
                    </div>
                    <button type="button" id="vivu-drawer-close" class="vivu-drawer-close" aria-label="Đóng bảng chọn">Đóng</button>
                </header>
                <div id="vivu-drawer-notice" class="vivu-drawer-notice" hidden></div>
                <div id="vivu-drawer-body" class="vivu-drawer-body"></div>
                <footer class="vivu-drawer-footer">
                    <button type="button" id="vivu-drawer-external-btn" class="vivu-drawer-ext-btn">
                        Tìm thêm nguồn trực tuyến
                    </button>
                    <button type="button" id="vivu-drawer-cancel-btn" class="vivu-drawer-close">Hủy</button>
                </footer>
            </div>
        `;
        document.body.appendChild(root);

        root.addEventListener('click', (e) => {
            if (e.target === root) close();
        });
        root.querySelector('#vivu-drawer-close')?.addEventListener('click', close);
        root.querySelector('#vivu-drawer-cancel-btn')?.addEventListener('click', close);
        root.querySelector('#vivu-drawer-external-btn')?.addEventListener('click', () => {
            if (activeOptions) fetchCandidates(true);
        });
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && root && !root.hidden) {
                close();
            }
        });
        return root;
    }

    function renderLoading(bodyEl) {
        bodyEl.innerHTML = `
            <div class="vivu-drawer-loading">
                <div class="vivu-drawer-skeleton"></div>
                <div class="vivu-drawer-skeleton"></div>
                <div class="vivu-drawer-skeleton"></div>
            </div>
        `;
    }

    function renderCandidates(data) {
        const root = ensureDrawerDom();
        const bodyEl = root.querySelector('#vivu-drawer-body');
        const noticeEl = root.querySelector('#vivu-drawer-notice');
        const extBtn = root.querySelector('#vivu-drawer-external-btn');
        if (!bodyEl) return;

        if (noticeEl) {
            if (data.notice) {
                noticeEl.textContent = data.notice;
                noticeEl.hidden = false;
            } else {
                noticeEl.hidden = true;
            }
        }
        if (extBtn) {
            extBtn.disabled = false;
            extBtn.textContent = data.external_used ? 'Đã tải thêm nguồn trực tuyến' : 'Tìm thêm nguồn trực tuyến';
        }

        const list = Array.isArray(data.candidates) ? data.candidates : [];
        if (!list.length) {
            bodyEl.innerHTML = `
                <div class="vivu-drawer-empty">
                    <p>Chưa tìm thấy điểm thay thế phù hợp trong khu vực này.</p>
                    <p class="text-xs mt-1 text-[var(--text-muted)]">Bạn có thể thử tìm thêm nguồn trực tuyến bên dưới.</p>
                </div>
            `;
            return;
        }

        bodyEl.innerHTML = list.map((cand, idx) => {
            const badges = Array.isArray(cand.fit_badges) ? cand.fit_badges : [];
            const detourText = cand.detour_km != null ? `+${Number(cand.detour_km).toFixed(1)} km` : '';
            const sourceLabel = cand.is_grounded_db ? 'Dữ liệu Vi Vu' : 'Nguồn trực tuyến · Tham khảo';
            const ratingText = cand.rating ? `${Number(cand.rating).toFixed(1)}/5` : '';
            return `
                <article class="vivu-drawer-card" data-cand-idx="${idx}">
                    <div class="vivu-drawer-card-main">
                        ${cand.image_url ? `<img src="${esc(cand.image_url)}" alt="${esc(cand.name)}" class="vivu-drawer-thumb" onerror="this.style.display='none'">` : ''}
                        <div class="min-w-0 flex-1 space-y-1">
                            <div class="flex flex-wrap items-center gap-1.5 text-[11px]">
                                <span class="vivu-drawer-source ${cand.is_grounded_db ? 'is-db' : 'is-ext'}">${esc(sourceLabel)}</span>
                                ${detourText ? `<span class="vivu-drawer-detour font-mono tabular-nums">${esc(detourText)}</span>` : ''}
                                ${ratingText ? `<span class="font-mono tabular-nums text-[var(--text-secondary)]">${esc(ratingText)}</span>` : ''}
                            </div>
                            <h3 class="vivu-drawer-cand-name">${esc(cand.name)}</h3>
                            ${cand.address ? `<p class="vivu-drawer-cand-addr">${esc(cand.address)}</p>` : ''}
                            ${badges.length ? `<div class="flex flex-wrap gap-1.5 pt-1">${badges.map((b) => `<span class="vivu-drawer-badge">${esc(b)}</span>`).join('')}</div>` : ''}
                        </div>
                    </div>
                    <div class="vivu-drawer-card-foot">
                        <span class="vivu-drawer-price font-mono tabular-nums">${esc(cand.price_display || 'Chưa rõ giá')}</span>
                        <button type="button" class="vivu-drawer-select-btn" data-select-cand="${idx}">Chọn thay thế</button>
                    </div>
                </article>
            `;
        }).join('');

        bodyEl.querySelectorAll('[data-select-cand]').forEach((btn) => {
            btn.addEventListener('click', () => {
                const idx = Number(btn.dataset.selectCand);
                const chosen = list[idx];
                if (chosen && typeof activeOptions?.onSelect === 'function') {
                    activeOptions.onSelect(chosen);
                }
                close();
            });
        });
    }

    async function fetchCandidates(forceExternal) {
        if (!activeOptions) return;
        const root = ensureDrawerDom();
        const bodyEl = root.querySelector('#vivu-drawer-body');
        const extBtn = root.querySelector('#vivu-drawer-external-btn');
        if (bodyEl && !forceExternal) renderLoading(bodyEl);
        if (extBtn && forceExternal) {
            extBtn.disabled = true;
            extBtn.textContent = 'Đang tìm kiếm...';
        }

        try {
            const resp = await fetch('/api/v1/itineraries/slot-candidates/', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': getCookie('csrftoken'),
                },
                body: JSON.stringify({
                    slot_id: activeOptions.slotId || '',
                    slot_type: activeOptions.slotType || 'attraction',
                    current_place_id: activeOptions.currentPlaceId || '',
                    area_name: activeOptions.areaName || '',
                    slot_context: activeOptions.slotContext || {},
                    force_external: Boolean(forceExternal),
                    limit: 8,
                }),
            });
            const data = await resp.json();
            if (!resp.ok) throw new Error(data.detail || 'Không thể tải danh sách gợi ý.');
            renderCandidates(data);
        } catch (err) {
            if (bodyEl) {
                bodyEl.innerHTML = `<div class="vivu-drawer-empty"><p>${esc(err.message || 'Lỗi tải gợi ý.')}</p></div>`;
            }
            if (extBtn) extBtn.disabled = false;
        }
    }

    function open(options) {
        activeOptions = options || {};
        lastTriggerEl = options?.triggerEl || document.activeElement;
        const root = ensureDrawerDom();
        const kicker = root.querySelector('#vivu-drawer-kicker');
        const title = root.querySelector('#vivu-drawer-title');
        if (kicker) kicker.textContent = options?.slotLabel ? `Đổi điểm · ${options.slotLabel}` : 'Đổi điểm dừng';
        if (title) title.textContent = options?.currentName ? `Thay thế: ${options.currentName}` : 'Gợi ý thay thế phù hợp';

        root.hidden = false;
        document.body.classList.add('overflow-hidden');
        root.querySelector('#vivu-drawer-close')?.focus();
        fetchCandidates(false);
    }

    function close() {
        const root = document.getElementById(DRAWER_ID);
        if (!root || root.hidden) return;
        root.hidden = true;
        document.body.classList.remove('overflow-hidden');
        if (lastTriggerEl && typeof lastTriggerEl.focus === 'function') {
            lastTriggerEl.focus();
        }
        lastTriggerEl = null;
    }

    window.ViVuSlotDrawer = { open, close };
})();
