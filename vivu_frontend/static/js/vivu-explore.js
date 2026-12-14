(() => {
    const form = document.querySelector('#explore-filter');
    const results = document.querySelector('#explore-results');
    const drawer = document.querySelector('#explore-detail');
    const status = document.querySelector('#explore-status');
    const actionStatus = document.querySelector('#explore-action-status');
    const details = document.querySelector('#explore-details');
    const loading = document.querySelector('#explore-loading');
    const empty = document.querySelector('#explore-empty');
    const failure = document.querySelector('#explore-error');
    const map = typeof L === 'undefined' ? null : L.map('explore-map', {zoomControl: false}).setView([16.1, 107.8], 5);
    const markers = map ? L.layerGroup().addTo(map) : null;
    const highlightLayer = map ? L.layerGroup().addTo(map) : null;
    if (map) {
        L.control.zoom({position: 'bottomright'}).addTo(map);
        window.vivuTiles(map);
    }
    let selected = null;
    let searchRequest;
    let heartPopTimer = null;
    const placesById = new Map();
    const favoriteButton = document.querySelector('#explore-favorite');
    const initialPlaceId = new URLSearchParams(window.location.search).get('place');
    const money = new Intl.NumberFormat('vi-VN');
    function element(tag, value) {
        const node = document.createElement(tag);
        if (value != null) node.textContent = value;
        return node;
    }
    function syncFavoriteButton(isSaved, animate = false) {
        if (!favoriteButton) return;
        const saved = Boolean(isSaved);
        favoriteButton.classList.toggle('is-saved', saved);
        favoriteButton.setAttribute('aria-pressed', saved ? 'true' : 'false');
        const label = favoriteButton.querySelector('.vivu-heart-label');
        if (label) label.textContent = saved ? 'Đã yêu thích' : 'Lưu yêu thích';
        if (animate) {
            favoriteButton.classList.remove('is-popping');
            void favoriteButton.offsetWidth;
            favoriteButton.classList.add('is-popping');
            clearTimeout(heartPopTimer);
            heartPopTimer = setTimeout(() => favoriteButton.classList.remove('is-popping'), 380);
        }
    }
    function highlightPlaceMarker(place) {
        if (!highlightLayer) return;
        highlightLayer.clearLayers();
        if (place && place.lat != null && place.lng != null) {
            L.circleMarker([place.lat, place.lng], {
                radius: 9,
                color: '#E11D48',
                fillColor: '#E11D48',
                fillOpacity: 0.9,
                weight: 2.5,
                className: 'vivu-poi-marker-highlight',
            }).addTo(highlightLayer);
        }
    }
    const closeButton = document.querySelector('#explore-close');
    const focus = window.vivuPanelFocus(drawer, closeButton, () => {
        selected = null;
        highlightLayer?.clearLayers();
    }, form.elements.q);
    const modes = {fast_lexical:'Từ khóa', hybrid_rrf:'Kết hợp', hybrid_rerank:'Kết hợp và xếp hạng lại', filter_browse:'Duyệt theo bộ lọc'};
    async function show(place, trigger) {
        selected = place;
        focus.open(trigger);
        actionStatus.textContent = '';
        syncFavoriteButton(Boolean(place.is_favorited), false);
        highlightPlaceMarker(place);
        const hasRating = place.rating != null && Number(place.rating) > 0;
        const ratingText = hasRating ? ('Đánh giá ' + Number(place.rating).toFixed(1) + '/5') : 'Chưa có đánh giá';
        const scoreBadge = place.recommendation_score != null
            ? (' · ' + ('Độ phù hợp đề xuất') + ': ' + Number(place.recommendation_score).toFixed(1) + '/100')
            : '';
        const priceLabel = place.price_display
            ? place.price_display
            : (place.price != null && Number(place.price) > 0 ? 'Chi phí ước tính: ' + money.format(place.price) + ' ₫' : 'Chưa có thông tin giá');
        const ratingLine = element('p', ratingText + scoreBadge + ' · ' + priceLabel);
        if (hasRating) {
            const star = element('span', '★ ');
            star.className = 'vivu-rating-star';
            star.setAttribute('aria-hidden', 'true');
            ratingLine.prepend(star);
        }
        let cleanAddress = (place.address || '').trim();
        if (cleanAddress && place.name && cleanAddress.toLowerCase().startsWith((place.name + ',').toLowerCase())) {
            cleanAddress = cleanAddress.slice(place.name.length + 1).trim();
        }
        const coverWrap = document.createElement('div');
        coverWrap.className = 'explore-detail-cover';
        const coverImg = document.createElement('img');
        coverImg.className = 'explore-detail-cover-img';
        coverImg.src = place.image_url || '/static/img/vivu-hoian.jpg';
        coverImg.alt = place.name || 'Ảnh địa điểm';
        coverImg.addEventListener('error', () => {
            if (!coverImg.dataset.fallbackApplied) {
                coverImg.dataset.fallbackApplied = '1';
                coverImg.src = '/static/img/vivu-hoian.jpg';
            }
        });
        coverWrap.append(coverImg);
        if (place.recommendation_score != null) {
            const coverScrim = document.createElement('div');
            coverScrim.className = 'explore-detail-cover-scrim';
            const coverBadge = element('span', 'Độ phù hợp đề xuất: ' + Number(place.recommendation_score).toFixed(1) + '/100');
            coverBadge.className = 'explore-cover-badge';
            coverWrap.append(coverScrim, coverBadge);
        }
        details.replaceChildren(coverWrap, element('h2', place.name), element('p', cleanAddress || place.province), ratingLine);
        if (Array.isArray(place.sources) && place.sources.length) {
            const sources = element('ul');
            sources.className = 'vivu-provenance';
            sources.setAttribute('aria-label', 'Nguồn dữ liệu');
            for (const source of place.sources) sources.append(element('li', source));
            details.append(sources);
        }
        if (modes[place.retrieval_mode]) details.append(element('p', 'Chế độ tìm kiếm: ' + modes[place.retrieval_mode]));
        if (place.match_reason) {
            details.append(Object.assign(element('p', place.match_reason), {className: 'vivu-hint'}));
        }
        const link = element('a', 'Mở trang địa điểm');
        link.href = '/places/' + place.id + '/';
        details.append(link);
        const newTrip = document.querySelector('#explore-new');
        if (newTrip) newTrip.href = '/accounts/itineraries/new/?place=' + place.id;
        try {
            const response = await fetch('/api/v1/places/' + place.id + '/');
            if (!response.ok || selected !== place) return;
            const info = await response.json();
            if (selected !== place) return;
            if (typeof info.is_favorited === 'boolean') {
                place.is_favorited = info.is_favorited;
                syncFavoriteButton(place.is_favorited, false);
            }
            if (info.moTa) details.append(element('p', info.moTa));
            if (info.gioMoCua || info.gioDongCua) details.append(element('p', [info.gioMoCua, info.gioDongCua].filter(Boolean).join(' – ')));
            let notes = info.luuY;
            try {
                const meta = JSON.parse(info.dacDiem || '{}');
                notes ||= meta.local_advice;
                if (meta.wikipedia?.url) {
                    const source = new URL(meta.wikipedia.url);
                    if (source.protocol === 'https:' && source.hostname === 'vi.wikipedia.org') {
                        const wiki = element('a', 'Nguồn: Wikipedia');
                        wiki.href = source.href;
                        details.append(wiki);
                    }
                }
            } catch {}
            if (typeof notes === 'string' && notes.trim()) {
                details.append(Object.assign(element('p', 'Lưu ý địa phương · ' + notes), {className:'vivu-hint'}));
            }
            const gallery = Array.isArray(info.hinhAnhs) ? info.hinhAnhs : [];
            const firstReal = gallery.find(photo => photo?.urlHinhAnh && /^https?:\/\//i.test(photo.urlHinhAnh));
            if (firstReal && coverImg.src.includes('/static/img/')) {
                coverImg.src = firstReal.urlHinhAnh;
            }
            const shownCoverUrl = coverImg.src;
            for (const photo of gallery.slice(0, 4)) {
                const url = new URL(photo.urlHinhAnh, location.origin);
                if (!['https:', 'http:'].includes(url.protocol) || url.href === shownCoverUrl) continue;
                const img = element('img');
                img.src = url.href;
                img.alt = photo.moTa || place.name;
                img.addEventListener('error', () => img.remove(), {once:true});
                details.append(img);
            }
        } catch { actionStatus.textContent = 'Không tải được thông tin bổ sung.'; }
    }
    async function search() {
        searchRequest?.abort();
        const request = new AbortController();
        searchRequest = request;
        const params = new URLSearchParams(new FormData(form));
        params.delete('csrfmiddlewaretoken');
        const center = map?.getCenter();
        if (center && params.get('radius')) {
            params.set('lat', center.lat);
            params.set('lng', center.lng);
        }
        status.textContent = 'Đang tìm…';
        loading.hidden = false;
        empty.hidden = true;
        failure.hidden = true;
        results.setAttribute('aria-busy', 'true');
        try {
            const response = await fetch('/places/explore-data/?' + params, {signal:request.signal});
            const data = await response.json();
            if (request !== searchRequest) return;
            if (!response.ok) throw new Error(data.error);
            results.replaceChildren();
            markers?.clearLayers();
            placesById.clear();
            status.textContent = data.places.length + ' địa điểm hiển thị' + (modes[data.retrieval_mode] ? ' · ' + modes[data.retrieval_mode] : '');
            empty.hidden = data.places.length !== 0;
            const coords = [];
            for (const place of data.places) {
                placesById.set(String(place.id), place);
                const btn = element('button');
                btn.type = 'button';
                btn.className = 'vivu-result-card';
                const thumb = document.createElement('img');
                thumb.className = 'vivu-result-thumb';
                thumb.src = place.image_url || '/static/img/vivu-hoian.jpg';
                thumb.alt = place.name || 'Ảnh địa điểm';
                thumb.loading = 'lazy';
                thumb.addEventListener('error', () => {
                    if (!thumb.dataset.fallbackApplied) {
                        thumb.dataset.fallbackApplied = '1';
                        thumb.src = '/static/img/vivu-hoian.jpg';
                    }
                });
                const content = document.createElement('div');
                content.className = 'vivu-result-content';
                const titleEl = element('strong', place.name);
                titleEl.className = 'vivu-result-title';
                const hasRating = place.rating != null && Number(place.rating) > 0;
                const ratingSummary = hasRating ? ('★ ' + Number(place.rating).toFixed(1)) : 'Chưa có đánh giá';
                const priceSummary = place.price_display || 'Chưa có thông tin giá';
                const metaText = [place.province, ratingSummary, priceSummary].filter(Boolean).join(' · ');
                const metaEl = element('span', metaText);
                metaEl.className = 'vivu-result-meta';
                content.append(titleEl, metaEl);
                if (place.recommendation_score != null) {
                    const scoreEl = element('span', 'Độ phù hợp đề xuất: ' + Number(place.recommendation_score).toFixed(1) + '/100');
                    scoreEl.className = 'vivu-result-score';
                    content.append(scoreEl);
                }
                if (place.match_reason && (place.retrieval_mode === 'hybrid_rerank' || place.retrieval_mode === 'hybrid_rrf')) {
                    const hint = element('small', place.match_reason);
                    hint.className = 'vivu-result-reason';
                    content.append(hint);
                }
                btn.append(thumb, content);
                btn.addEventListener('click', () => {
                    if (map && place.lat != null && place.lng != null) map.setView([place.lat, place.lng], 14);
                    show(place, btn);
                });
                results.append(btn);
                if (map && place.lat != null && place.lng != null) {
                    coords.push([place.lat, place.lng]);
                    L.circleMarker([place.lat, place.lng], {radius:6, className:'vivu-poi-marker', fillOpacity:.8})
                        .addTo(markers).on('click', () => show(place, btn));
                }
            }
            if (coords.length && !params.get('radius') && (params.get('q') || params.get('province')) && !initialPlaceId) {
                const boundsOpts = window.innerWidth >= 1024
                    ? {paddingTopLeft: [420, 96], paddingBottomRight: [24, 24], maxZoom: 12}
                    : {padding: [24, 24], maxZoom: 12};
                map.fitBounds(coords, boundsOpts);
            }
        } catch (error) {
            if (request === searchRequest && error.name !== 'AbortError') {
                status.textContent = error.message || 'Không tải được địa điểm.';
                failure.hidden = false;
            }
        } finally {
            if (request === searchRequest) {
                loading.hidden = true;
                results.setAttribute('aria-busy', 'false');
            }
        }
    }
    async function act(action, fields = new FormData()) {
        if (!selected) return;
        const isFavAction = action === 'favorite';
        if (isFavAction && favoriteButton) favoriteButton.disabled = true;
        try {
            const response = await fetch('/places/' + selected.id + '/action/' + action + '/', {
                method:'POST', headers:{'X-CSRFToken':form.elements.csrfmiddlewaretoken.value}, body:fields,
            });
            if (!response.ok || response.redirected) throw new Error();
            const data = await response.json();
            if (isFavAction) {
                const saved = Boolean(data.saved);
                selected.is_favorited = saved;
                const cached = placesById.get(String(selected.id));
                if (cached) cached.is_favorited = saved;
                syncFavoriteButton(saved, saved);
                actionStatus.textContent = saved ? 'Đã lưu yêu thích.' : 'Đã bỏ yêu thích.';
            } else {
                actionStatus.textContent = data.saved ? 'Đã lưu.' : 'Đã cập nhật.';
            }
        } catch {
            actionStatus.textContent = 'Không lưu được. Kiểm tra chuyến đi hoặc phiên đăng nhập.';
        } finally {
            if (isFavAction && favoriteButton) favoriteButton.disabled = false;
        }
    }
    const sidebar = document.querySelector('#explore-sidebar');
    const filterToggle = document.querySelector('#explore-filter-toggle');
    const filterDrawer = document.querySelector('#explore-filter-drawer');
    const panelToggle = document.querySelector('#explore-panel-toggle');
    const categoryButtons = document.querySelectorAll('[data-explore-category]');

    function syncCategoryPills(val) {
        categoryButtons.forEach(btn => {
            btn.classList.toggle('is-active', (btn.dataset.exploreCategory || '') === (val || ''));
        });
    }

    filterToggle?.addEventListener('click', () => {
        if (!filterDrawer) return;
        const willOpen = filterDrawer.hidden;
        filterDrawer.hidden = !willOpen;
        filterToggle.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
    });

    panelToggle?.addEventListener('click', () => {
        if (!sidebar) return;
        const collapsed = sidebar.classList.toggle('is-collapsed');
        panelToggle.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
        const svg = panelToggle.querySelector('svg');
        if (svg) svg.style.transform = collapsed ? 'rotate(180deg)' : '';
    });

    form.addEventListener('submit', event => { event.preventDefault(); search(); });
    document.querySelector('#explore-retry').addEventListener('click', search);
    form.elements.category.addEventListener('change', () => {
        syncCategoryPills(form.elements.category.value);
        search();
    });
    form.elements.province?.addEventListener('change', search);
    categoryButtons.forEach(button => {
        button.addEventListener('click', () => {
            const cat = button.dataset.exploreCategory || '';
            form.elements.category.value = cat;
            syncCategoryPills(cat);
            search();
        });
    });
    closeButton.addEventListener('click', focus.close);
    document.querySelector('#explore-favorite')?.addEventListener('click', () => act('favorite'));
    document.querySelector('#explore-report-issue')?.addEventListener('click', async () => {
        if (!selected) return;
        const btn = document.querySelector('#explore-report-issue');
        btn.disabled = true;
        try {
            const response = await fetch('/places/' + selected.id + '/report-issue/', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': form.elements.csrfmiddlewaretoken.value,
                },
                body: JSON.stringify({ issue_type: 'closed_or_moved' }),
            });
            const data = await response.json().catch(() => ({}));
            if (!response.ok) throw new Error(data.error || 'Không gửi được báo cáo.');
            actionStatus.textContent = data.message || 'Cảm ơn bạn! Phản hồi đã được ghi nhận.';
        } catch (err) {
            actionStatus.textContent = err.message || 'Không gửi được báo cáo.';
        } finally {
            btn.disabled = false;
        }
    });
    document.querySelector('#explore-add')?.addEventListener('submit', event => {
        event.preventDefault();
        const fields = new FormData(event.currentTarget);
        if (fields.get('trip')) act('add', fields);
    });
    async function openDeepLinkedPlace(placeId) {
        if (!placeId || !/^\d+$/.test(placeId)) return;
        try {
            const response = await fetch('/places/explore-data/?place=' + encodeURIComponent(placeId));
            if (!response.ok) return;
            const data = await response.json();
            const target = Array.isArray(data.places) ? data.places[0] : null;
            if (!target) return;
            if (map && target.lat != null && target.lng != null) {
                map.setView([target.lat, target.lng], 15);
            }
            await show(target);
        } catch {}
    }

    search();
    if (initialPlaceId) {
        openDeepLinkedPlace(initialPlaceId);
    }
})();
