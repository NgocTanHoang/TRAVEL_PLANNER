(() => {
    const form = document.querySelector('#manual-trip');
    const target = document.querySelector('#manual-days');
    const initial = JSON.parse(document.querySelector('#manual-initial').textContent);
    const money = new Intl.NumberFormat('vi-VN');
    const colors = ['#2ea879', '#668be3', '#d99346', '#c278cc'];

    const VIETNAM_CENTER = [16.05, 108.20];
    const VIETNAM_BOUNDS = (typeof L !== 'undefined' && typeof L.latLngBounds === 'function')
        ? L.latLngBounds([6.0, 102.0], [24.0, 118.0])
        : null;

    const DEST_COORDS = {
        'da lat': [11.9404, 108.4583],
        'vung tau': [10.3460, 107.0843],
        'hoi an': [15.8801, 108.3380],
        'da nang': [16.0544, 108.2022],
        'ha noi': [21.0285, 105.8542],
        'ho chi minh': [10.7769, 106.7009],
        'sai gon': [10.7769, 106.7009],
        'nha trang': [12.2388, 109.1967],
        'phu quoc': [10.2899, 103.9840],
        'hue': [16.4637, 107.5909],
        'ha long': [20.9517, 107.0748],
        'sa pa': [22.3364, 103.8438],
        'sapa': [22.3364, 103.8438],
        'can tho': [10.0452, 105.7469],
        'dong nai': [10.9465, 106.8427],
        'quy nhon': [13.7830, 109.2197],
        'phan thiet': [10.9289, 108.1021],
        'mui ne': [10.9333, 108.2872],
        'ninh binh': [20.2506, 105.9745],
        'ha giang': [22.8233, 104.9836],
        'con dao': [8.6833, 106.6000]
    };

    const days = (initial.daily_itinerary || []).map(day => (day.timeline || []).map(stop => ({
        ...stop,
        name: stop.name || stop.activity_name || stop.activity || stop.title || '',
        lat: stop.lat ?? stop.latitude ?? stop.viDo ?? '',
        lng: stop.lng ?? stop.longitude ?? stop.kinhDo ?? ''
    })));
    if (!days.length) days.push([]);

    const placeEl = document.querySelector('#manual-place');
    if (placeEl) {
        days[0].push({ ...placeEl.dataset, place_id: placeEl.dataset.id });
    }

    const mapEl = document.querySelector('#manual-map');
    const map = (typeof L === 'undefined' || !mapEl)
        ? null
        : L.map(mapEl, {
            minZoom: 5,
            maxZoom: 18,
            maxBounds: VIETNAM_BOUNDS || undefined,
            maxBoundsViscosity: 0.9
        }).setView(VIETNAM_CENTER, 6);
    const routes = map ? L.layerGroup().addTo(map) : null;

    if (map) {
        window.vivuTiles(map, { minZoom: 5, maxZoom: 18 });
        const ensureMapSize = () => map.invalidateSize({ animate: false });
        requestAnimationFrame(ensureMapSize);
        setTimeout(ensureMapSize, 250);
        window.addEventListener('resize', ensureMapSize);
        if (typeof ResizeObserver !== 'undefined') {
            new ResizeObserver(ensureMapSize).observe(mapEl);
        }
    }

    let dragged = null;
    let activeDay = 0;
    let focusedStop = null;
    let activeDropdown = null;

    function normalizeAscii(value) {
        return String(value || '')
            .normalize('NFD')
            .replace(/[\u0300-\u036f]/g, '')
            .replace(/đ/g, 'd')
            .replace(/Đ/g, 'D')
            .toLowerCase()
            .trim();
    }

    function hasValidCoords(stop) {
        if (!stop || stop.lat == null || stop.lng == null || stop.lat === '' || stop.lng === '') return false;
        const lat = Number(stop.lat);
        const lng = Number(stop.lng);
        return Number.isFinite(lat) && Number.isFinite(lng) && Math.abs(lat) <= 90 && Math.abs(lng) <= 180;
    }

    function anyStopHasCoords() {
        return days.some(stops => stops.some(hasValidCoords));
    }

    function closeAllDropdowns() {
        document.querySelectorAll('.manual-poi-dropdown').forEach(el => el.remove());
        activeDropdown = null;
    }

    document.addEventListener('click', event => {
        if (activeDropdown && !activeDropdown.contains(event.target)) {
            closeAllDropdowns();
        }
    });

    document.addEventListener('keydown', event => {
        if (event.key === 'Escape') {
            closeAllDropdowns();
        }
    });

    const cost = stops => stops.reduce((sum, stop) => sum + (Number(stop.cost) || 0), 0);

    function refreshWarnings() {
        const warningsEl = document.querySelector('#manual-warnings');
        if (!warningsEl) return;
        const warnings = [];
        const budget = Number(form.elements.budget?.value || 0);
        const totalCost = days.reduce((sum, day) => sum + cost(day), 0);
        if (budget > 0 && totalCost > budget) {
            warnings.push(`Cảnh báo ngân sách: tổng chi phí ước tính (${money.format(totalCost)} ₫) vượt ngân sách đã đặt (${money.format(budget)} ₫).`);
        }
        let missingCoords = 0;
        days.forEach(stops => {
            stops.forEach(stop => {
                const hasName = String(stop.name || '').trim().length > 0;
                if (!hasName) return;
                if (!hasValidCoords(stop)) missingCoords += 1;
            });
        });
        if (missingCoords > 0) {
            warnings.push(`Cảnh báo tọa độ: có ${missingCoords} điểm dừng chưa ghim tọa độ nên chưa hiển thị trên bản đồ/tuyến tối ưu.`);
        }
        warningsEl.replaceChildren(...warnings.map(msg => {
            const p = document.createElement('p');
            p.textContent = msg;
            return p;
        }));
        warningsEl.hidden = warnings.length === 0;
    }

    function totals() {
        target.querySelectorAll('[data-day-total]').forEach(el => {
            el.textContent = 'Chi phí ngày: ' + money.format(cost(days[+el.dataset.dayTotal])) + ' ₫';
        });
        document.querySelector('#manual-total').textContent =
            'Tổng ước tính: ' + money.format(days.reduce((sum, day) => sum + cost(day), 0)) + ' ₫';
        refreshWarnings();
    }

    function redrawMap() {
        if (!map || !routes) return;
        routes.clearLayers();
        const bounds = [];
        days.forEach((stops, index) => {
            const line = [];
            stops.forEach((stop, i) => {
                if (!hasValidCoords(stop)) return;
                const point = [Number(stop.lat), Number(stop.lng)];
                const marker = L.marker(point, {
                    icon: L.divIcon({ className: 'vivu-map-number', html: String(i + 1), iconSize: [26, 26] })
                }).addTo(routes);
                const hint = document.createElement('span');
                hint.textContent = `Ngày ${index + 1} · ${stop.name || 'Điểm dừng'}`;
                marker.bindTooltip(hint);
                line.push(point);
                bounds.push(point);
            });
            if (line.length > 1) {
                L.polyline(line, { color: colors[index % colors.length], weight: 3.5, opacity: 0.85 }).addTo(routes);
            }
        });
        if (bounds.length) {
            map.fitBounds(bounds, { padding: [28, 28], maxZoom: 13 });
        }
    }

    async function centerMapOnDestination(rawDest) {
        if (!map || anyStopHasCoords()) return;
        const norm = normalizeAscii(rawDest);
        if (!norm) return;

        for (const [key, coords] of Object.entries(DEST_COORDS)) {
            if (norm.includes(key)) {
                map.flyTo(coords, 12, { duration: 0.55 });
                return;
            }
        }

        try {
            const resp = await fetch(`/places/explore-data/?q=${encodeURIComponent(rawDest.trim())}`);
            if (!resp.ok) return;
            const data = await resp.json();
            const hit = (data.places || []).find(p => Number.isFinite(Number(p.lat)) && Number.isFinite(Number(p.lng)));
            if (hit) {
                map.flyTo([Number(hit.lat), Number(hit.lng)], 12, { duration: 0.55 });
            }
        } catch {
            // Silent fallback: keep Vietnam view
        }
    }

    function move(from, row, to, index) {
        const [stop] = days[from].splice(row, 1);
        if (stop) days[to].splice(index, 0, stop);
        activeDay = to;
        focusedStop = null;
        render();
    }

    function makeActionLink(label, click, extraClass = '') {
        const control = document.createElement('button');
        control.type = 'button';
        control.className = `manual-link-action ${extraClass}`.trim();
        control.textContent = label;
        control.addEventListener('click', click);
        return control;
    }

    async function fetchPoiSuggestions(query) {
        const dest = String(form.elements.destination?.value || '').trim();
        const buildUrl = (province) => {
            const params = new URLSearchParams({ q: query });
            if (province) params.set('province', province);
            return `/places/explore-data/?${params.toString()}`;
        };

        try {
            if (dest) {
                const scopedResp = await fetch(buildUrl(dest));
                if (scopedResp.ok) {
                    const scopedData = await scopedResp.json();
                    if (Array.isArray(scopedData.places) && scopedData.places.length > 0) {
                        return scopedData.places.slice(0, 6);
                    }
                }
            }
            const resp = await fetch(buildUrl(''));
            if (!resp.ok) return [];
            const data = await resp.json();
            return (data.places || []).slice(0, 6);
        } catch {
            return [];
        }
    }

    function renderPoiDropdown(wrap, stop, day, row, nameField, hiddenLat, hiddenLng, costField, coordChip) {
        let timer = null;

        const openSuggestions = async (query) => {
            const trimmed = String(query || '').trim();
            if (trimmed.length < 2) {
                closeAllDropdowns();
                return;
            }
            const places = await fetchPoiSuggestions(trimmed);
            closeAllDropdowns();
            if (!places.length || document.activeElement !== nameField) return;

            const dropdown = document.createElement('div');
            dropdown.className = 'manual-poi-dropdown';
            dropdown.setAttribute('role', 'listbox');

            places.forEach(place => {
                const opt = document.createElement('button');
                opt.type = 'button';
                opt.className = 'manual-poi-option';
                opt.setAttribute('role', 'option');

                const titleEl = document.createElement('span');
                titleEl.className = 'font-semibold text-[var(--text-primary)] truncate';
                titleEl.textContent = place.name || '';

                const metaParts = [place.province, place.category, place.price_display].filter(Boolean);
                const metaEl = document.createElement('span');
                metaEl.className = 'manual-poi-meta truncate';
                metaEl.textContent = metaParts.join(' · ');

                opt.append(titleEl, metaEl);
                opt.addEventListener('mousedown', ev => {
                    ev.preventDefault();
                    stop.place_id = place.id;
                    stop.name = place.name || '';
                    stop.lat = place.lat ?? '';
                    stop.lng = place.lng ?? '';
                    if (Number(place.price) > 0) {
                        stop.cost = Math.round(Number(place.price));
                        costField.value = String(stop.cost);
                    }
                    nameField.value = stop.name;
                    hiddenLat.value = stop.lat;
                    hiddenLng.value = stop.lng;
                    if (hasValidCoords(stop)) {
                        coordChip.textContent = 'Đã ghim tọa độ';
                        coordChip.classList.add('is-pinned');
                        if (map) {
                            map.flyTo([Number(stop.lat), Number(stop.lng)], 14, { duration: 0.5 });
                        }
                    }
                    closeAllDropdowns();
                    totals();
                    redrawMap();
                });
                dropdown.appendChild(opt);
            });

            wrap.appendChild(dropdown);
            activeDropdown = wrap;
        };

        nameField.addEventListener('input', () => {
            stop.name = nameField.value;
            clearTimeout(timer);
            timer = setTimeout(() => openSuggestions(nameField.value), 250);
            totals();
        });

        nameField.addEventListener('focus', () => {
            activeDay = day;
            focusedStop = { day, row };
        });

        nameField.addEventListener('blur', () => {
            setTimeout(() => {
                if (activeDropdown === wrap) closeAllDropdowns();
            }, 150);
        });
    }

    function render() {
        closeAllDropdowns();
        target.replaceChildren();
        days.forEach((stops, day) => {
            const section = document.createElement('section');
            section.className = 'manual-day-section';
            section.dataset.dayIndex = day;

            const dayHead = document.createElement('div');
            dayHead.className = 'flex items-center justify-between gap-2 pb-1';
            const title = document.createElement('h2');
            title.className = 'text-sm font-bold text-[var(--text-primary)]';
            title.textContent = 'Ngày ' + (day + 1);
            const total = document.createElement('p');
            total.className = 'font-mono tabular-nums text-xs font-semibold text-[var(--text-secondary)]';
            total.dataset.dayTotal = day;
            dayHead.append(title, total);
            section.append(dayHead);

            section.addEventListener('dragover', event => event.preventDefault());
            section.addEventListener('drop', event => {
                event.preventDefault();
                if (!dragged) return;
                const rowEl = event.target.closest('[data-stop-index]');
                let index = rowEl ? Number(rowEl.dataset.stopIndex) : stops.length;
                if (dragged.day === day && index > dragged.row) index--;
                move(dragged.day, dragged.row, day, index);
                dragged = null;
            });

            stops.forEach((stop, row) => {
                const item = document.createElement('div');
                item.className = 'manual-stop-item';
                item.dataset.stopIndex = row;

                const baseline = document.createElement('div');
                baseline.className = 'manual-stop-baseline';

                const handle = document.createElement('button');
                handle.type = 'button';
                handle.className = 'manual-drag-handle';
                handle.title = 'Kéo để sắp xếp';
                handle.setAttribute('aria-label', 'Kéo để sắp xếp điểm dừng');
                handle.textContent = '⋮⋮';
                handle.draggable = true;
                handle.addEventListener('dragstart', event => {
                    dragged = { day, row };
                    event.dataTransfer.setData('text/plain', stop.name || '');
                });
                handle.addEventListener('dragend', () => { dragged = null; });

                const poiWrap = document.createElement('div');
                poiWrap.className = 'manual-poi-wrap';
                const nameField = document.createElement('input');
                nameField.type = 'text';
                nameField.placeholder = 'Tìm hoặc nhập tên điểm dừng…';
                nameField.setAttribute('aria-label', `Tên điểm dừng ${row + 1} ngày ${day + 1}`);
                nameField.value = stop.name ?? '';
                poiWrap.appendChild(nameField);

                const hiddenLat = document.createElement('input');
                hiddenLat.type = 'hidden';
                hiddenLat.dataset.coord = 'lat';
                hiddenLat.value = stop.lat ?? '';

                const hiddenLng = document.createElement('input');
                hiddenLng.type = 'hidden';
                hiddenLng.dataset.coord = 'lng';
                hiddenLng.value = stop.lng ?? '';

                const timeField = document.createElement('input');
                timeField.type = 'time';
                timeField.className = 'manual-time-input font-mono tabular-nums';
                timeField.setAttribute('aria-label', 'Giờ bắt đầu');
                timeField.value = stop.time_start ?? '';
                timeField.addEventListener('input', () => { stop.time_start = timeField.value; });

                const costField = document.createElement('input');
                costField.type = 'number';
                costField.min = '0';
                costField.step = '1';
                costField.placeholder = '0 ₫';
                costField.className = 'manual-cost-input font-mono tabular-nums';
                costField.setAttribute('aria-label', 'Chi phí (₫)');
                costField.value = stop.cost ?? '';
                costField.addEventListener('input', () => {
                    stop.cost = costField.value;
                    totals();
                });

                const delBtn = document.createElement('button');
                delBtn.type = 'button';
                delBtn.className = 'manual-remove-btn';
                delBtn.title = 'Xóa điểm dừng';
                delBtn.setAttribute('aria-label', 'Xóa điểm dừng');
                delBtn.textContent = '×';
                delBtn.addEventListener('click', () => {
                    stops.splice(row, 1);
                    focusedStop = null;
                    render();
                });

                baseline.append(handle, poiWrap, timeField, costField, delBtn, hiddenLat, hiddenLng);

                const metaRow = document.createElement('div');
                metaRow.className = 'manual-stop-meta';

                const pinned = hasValidCoords(stop);
                const coordChip = document.createElement('button');
                coordChip.type = 'button';
                coordChip.className = `manual-coord-chip ${pinned ? 'is-pinned' : ''}`.trim();
                coordChip.textContent = pinned ? 'Đã ghim tọa độ' : 'Chưa có tọa độ';
                coordChip.title = pinned
                    ? 'Đã có tọa độ trên bản đồ (bấm để chọn lại trên bản đồ)'
                    : 'Bấm để chọn điểm dừng này rồi bấm lên bản đồ để ghim';
                coordChip.addEventListener('click', () => {
                    activeDay = day;
                    focusedStop = { day, row, armPin: true };
                    nameField.focus();
                    const feedback = document.querySelector('#manual-feedback');
                    if (feedback) {
                        feedback.textContent = `Hãy bấm lên bản đồ để ghim tọa độ cho "${stop.name || `Điểm dừng ${row + 1}`}".`;
                    }
                });

                const reorderGroup = document.createElement('div');
                reorderGroup.className = 'flex flex-wrap items-center gap-1.5';
                if (row > 0) reorderGroup.append(makeActionLink('↑', () => move(day, row, day, row - 1)));
                if (row < stops.length - 1) reorderGroup.append(makeActionLink('↓', () => move(day, row, day, row + 1)));
                if (day > 0) reorderGroup.append(makeActionLink('← Ngày trước', () => move(day, row, day - 1, days[day - 1].length)));
                if (day < days.length - 1) reorderGroup.append(makeActionLink('Ngày sau →', () => move(day, row, day + 1, days[day + 1].length)));

                metaRow.append(coordChip, reorderGroup);
                renderPoiDropdown(poiWrap, stop, day, row, nameField, hiddenLat, hiddenLng, costField, coordChip);

                item.append(baseline, metaRow);
                section.append(item);
            });

            const dayFoot = document.createElement('div');
            dayFoot.className = 'flex flex-wrap items-center gap-2 pt-2';
            const addStopBtn = document.createElement('button');
            addStopBtn.type = 'button';
            addStopBtn.className = 'manual-ghost-btn';
            addStopBtn.textContent = '+ Thêm điểm dừng';
            addStopBtn.addEventListener('click', () => {
                activeDay = day;
                stops.push({ name: '', cost: 0, lat: '', lng: '', time_start: '' });
                focusedStop = { day, row: stops.length - 1 };
                render();
                const daySection = target.querySelector(`[data-day-index="${day}"]`);
                const lastInput = daySection?.querySelector('.manual-stop-item:last-of-type input[type="text"]');
                if (lastInput) lastInput.focus();
            });
            dayFoot.append(addStopBtn);

            if (days.length > 1 && !stops.length) {
                const delDayBtn = makeActionLink('Bỏ ngày trống', () => {
                    days.splice(day, 1);
                    activeDay = Math.max(0, Math.min(activeDay, days.length - 1));
                    render();
                }, 'manual-link-danger ml-auto');
                dayFoot.append(delDayBtn);
            }

            section.append(dayFoot);
            target.append(section);
        });

        totals();
        redrawMap();
    }

    async function reverseGeocodePoint(lat, lng) {
        try {
            const resp = await fetch(`/api/v1/locations/reverse-geocode/?lat=${lat}&lon=${lng}`);
            if (resp.ok) {
                const data = await resp.json();
                const label = data.address || data.location;
                if (label) {
                    return String(label).split(',')[0].trim().slice(0, 120);
                }
            }
        } catch {
            // Fall through to coordinate label
        }
        return `Điểm ghim (${lat.toFixed(4)}, ${lng.toFixed(4)})`;
    }

    if (map) {
        map.on('click', async event => {
            const lat = Number(event.latlng.lat.toFixed(6));
            const lng = Number(event.latlng.lng.toFixed(6));

            if (
                focusedStop &&
                days[focusedStop.day] &&
                days[focusedStop.day][focusedStop.row] &&
                (focusedStop.armPin || !hasValidCoords(days[focusedStop.day][focusedStop.row]))
            ) {
                const targetStop = days[focusedStop.day][focusedStop.row];
                targetStop.lat = lat;
                targetStop.lng = lng;
                if (!String(targetStop.name || '').trim()) {
                    targetStop.name = await reverseGeocodePoint(lat, lng);
                }
                focusedStop = null;
                render();
                return;
            }

            const targetDayIndex = Math.max(0, Math.min(activeDay, days.length - 1));
            const newStop = {
                name: `Điểm ghim (${lat.toFixed(4)}, ${lng.toFixed(4)})`,
                lat,
                lng,
                cost: 0,
                time_start: ''
            };
            days[targetDayIndex].push(newStop);
            focusedStop = null;
            render();

            const resolvedLabel = await reverseGeocodePoint(lat, lng);
            if (resolvedLabel && resolvedLabel !== newStop.name) {
                newStop.name = resolvedLabel;
                render();
            }
        });
    }

    let destTimer = null;
    if (form.elements.destination) {
        form.elements.destination.addEventListener('input', () => {
            clearTimeout(destTimer);
            destTimer = setTimeout(() => centerMapOnDestination(form.elements.destination.value), 350);
        });
        form.elements.destination.addEventListener('change', () => {
            centerMapOnDestination(form.elements.destination.value);
        });
    }

    document.querySelector('#add-day').addEventListener('click', () => {
        if (days.length < 60) {
            days.push([]);
            activeDay = days.length - 1;
            render();
        }
    });

    const optimizeBtn = document.querySelector('#optimize-route-btn');
    const optimizeHint = document.querySelector('#optimize-route-hint');

    function syncOptimizeState() {
        if (!optimizeBtn) return;
        const saved = Boolean(form.dataset.tripId);
        optimizeBtn.disabled = !saved;
        if (saved) {
            optimizeBtn.removeAttribute('aria-disabled');
            if (optimizeHint) {
                optimizeHint.textContent = '';
                optimizeHint.hidden = true;
            }
        } else {
            optimizeBtn.setAttribute('aria-disabled', 'true');
            if (optimizeHint) {
                optimizeHint.textContent = 'Lưu chuyến đi trước để mở khóa tối ưu tuyến đường.';
                optimizeHint.hidden = false;
            }
        }
    }

    if (optimizeBtn) {
        optimizeBtn.addEventListener('click', async () => {
            const feedback = document.querySelector('#manual-feedback');
            const tripId = form.dataset.tripId;
            if (!tripId) {
                feedback.textContent = 'Hãy lưu chuyến đi trước khi tối ưu tuyến đường.';
                return;
            }
            optimizeBtn.disabled = true;
            feedback.textContent = 'Đang tối ưu tuyến đường…';
            try {
                const response = await fetch(`/api/trips/${tripId}/optimize-route/`, {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                        'X-CSRFToken': form.elements.csrfmiddlewaretoken.value
                    },
                    body: JSON.stringify({})
                });
                const result = await response.json();
                if (!response.ok) throw new Error(result.error || 'Không thể tối ưu tuyến đường.');
                if (Array.isArray(result.daily_itinerary)) {
                    days.splice(0, days.length, ...result.daily_itinerary.map(day => (day.timeline || []).map(stop => ({
                        ...stop,
                        name: stop.name || stop.activity_name || stop.activity || stop.title || '',
                        lat: stop.lat ?? stop.latitude ?? stop.viDo ?? '',
                        lng: stop.lng ?? stop.longitude ?? stop.kinhDo ?? ''
                    }))));
                    render();
                }
                const beforeKm = Number(result.distance_before_km);
                const afterKm = Number(result.distance_after_km);
                const savedKm = Number(result.distance_saved_km || 0);
                const savedPct = Number(result.distance_saved_pct || 0);
                if (savedKm > 0 && Number.isFinite(beforeKm) && Number.isFinite(afterKm)) {
                    feedback.textContent = `Ước tính tuyến đường tối ưu: ${beforeKm.toFixed(1).replace('.', ',')} km → ${afterKm.toFixed(1).replace('.', ',')} km (giảm ${savedPct.toFixed(1).replace('.', ',')}%).`;
                } else if (savedKm > 0) {
                    feedback.textContent = `Ước tính đã tối ưu tuyến đường: giảm ${savedKm.toFixed(1).replace('.', ',')} km di chuyển (${savedPct.toFixed(1).replace('.', ',')}%).`;
                } else {
                    feedback.textContent = 'Tuyến đường hiện tại đã tối ưu.';
                }
            } catch (error) {
                feedback.textContent = error.message || 'Không thể tối ưu tuyến đường.';
            } finally {
                syncOptimizeState();
            }
        });
    }

    form.elements.budget?.addEventListener('input', refreshWarnings);
    syncOptimizeState();

    form.addEventListener('submit', async event => {
        event.preventDefault();
        const feedback = document.querySelector('#manual-feedback');
        const payload = Object.fromEntries(new FormData(form));
        delete payload.csrfmiddlewaretoken;
        payload.days = days;
        try {
            const response = await fetch(location.pathname, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': form.elements.csrfmiddlewaretoken.value
                },
                body: JSON.stringify(payload)
            });
            const result = await response.json();
            if (!response.ok) throw new Error(result.error);
            if (!form.dataset.tripId) {
                location.href = '/accounts/itineraries/' + result.id + '/edit/';
            } else {
                syncOptimizeState();
                feedback.textContent = 'Đã lưu chuyến đi.';
            }
        } catch (error) {
            feedback.textContent = error.message || 'Không lưu được chuyến đi.';
        }
    });

    render();
    if (initial.destination && !anyStopHasCoords()) {
        centerMapOnDestination(initial.destination);
    }
})();
