(() => {
    const form = document.querySelector('#explore-filter');
    const results = document.querySelector('#explore-results');
    const drawer = document.querySelector('#explore-detail');
    const status = document.querySelector('#explore-status');
    const actionStatus = document.querySelector('#explore-action-status');
    const details = document.querySelector('#explore-details');
    const map = typeof L === 'undefined' ? null : L.map('explore-map').setView([16.1, 107.8], 5);
    const markers = map ? L.layerGroup().addTo(map) : null;
    if (map) window.vivuTiles(map);
    let selected = null;
    let searchRequest;
    const money = new Intl.NumberFormat('vi-VN');
    function element(tag, value) {
        const node = document.createElement(tag);
        if (value != null) node.textContent = value;
        return node;
    }
    async function show(place) {
        selected = place;
        drawer.hidden = false;
        actionStatus.textContent = '';
        details.replaceChildren(element('h2', place.name), element('p', place.address || place.province),
            element('p', 'Đánh giá ' + place.rating + '/5' + (place.price == null ? '' : ' · ' + money.format(place.price) + ' ₫')));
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
            for (const photo of (info.hinhAnhs || []).slice(0, 3)) {
                const url = new URL(photo.urlHinhAnh, location.origin);
                if (!['https:', 'http:'].includes(url.protocol)) continue;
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
        searchRequest = new AbortController();
        const params = new URLSearchParams(new FormData(form));
        params.delete('csrfmiddlewaretoken');
        const center = map?.getCenter();
        if (center && params.get('radius')) {
            params.set('lat', center.lat);
            params.set('lng', center.lng);
        }
        status.textContent = 'Đang tìm…';
        try {
            const response = await fetch('/places/explore-data/?' + params, {signal:searchRequest.signal});
            const data = await response.json();
            if (!response.ok) throw new Error(data.error);
            results.replaceChildren();
            markers?.clearLayers();
            status.textContent = data.places.length + ' địa điểm hiển thị';
            const coords = [];
            for (const place of data.places) {
                const btn = element('button', place.name + ' · ' + place.province);
                btn.type = 'button';
                btn.addEventListener('click', () => {
                    if (map && place.lat != null && place.lng != null) map.setView([place.lat, place.lng], 14);
                    show(place);
                });
                results.append(btn);
                if (map && place.lat != null && place.lng != null) {
                    coords.push([place.lat, place.lng]);
                    L.circleMarker([place.lat, place.lng], {radius:6, color:'#74dfb5', fillOpacity:.8})
                        .addTo(markers).on('click', () => show(place));
                }
            }
            if (coords.length && !params.get('radius') && (params.get('q') || params.get('province'))) {
                map.fitBounds(coords, {padding:[24,24], maxZoom:12});
            }
        } catch (error) {
            if (error.name !== 'AbortError') status.textContent = error.message || 'Không tải được địa điểm.';
        }
    }
    async function act(action, fields = new FormData()) {
        if (!selected) return;
        try {
            const response = await fetch('/places/' + selected.id + '/action/' + action + '/', {
                method:'POST', headers:{'X-CSRFToken':form.elements.csrfmiddlewaretoken.value}, body:fields,
            });
            if (!response.ok || response.redirected) throw new Error();
            const data = await response.json();
            actionStatus.textContent = data.saved ? 'Đã lưu.' : 'Đã bỏ yêu thích.';
        } catch { actionStatus.textContent = 'Không lưu được. Kiểm tra chuyến đi hoặc phiên đăng nhập.'; }
    }
    form.addEventListener('submit', event => { event.preventDefault(); search(); });
    form.elements.category.addEventListener('change', search);
    document.querySelectorAll('[data-explore-category]').forEach(button => {
        button.addEventListener('click', () => {
            form.elements.category.value = button.dataset.exploreCategory;
            search();
        });
    });
    document.querySelector('#explore-close').addEventListener('click', () => { drawer.hidden = true; selected = null; });
    document.querySelector('#explore-favorite')?.addEventListener('click', () => act('favorite'));
    document.querySelector('#explore-add')?.addEventListener('submit', event => {
        event.preventDefault();
        const fields = new FormData(event.currentTarget);
        if (fields.get('trip')) act('add', fields);
    });
    search();
})();
