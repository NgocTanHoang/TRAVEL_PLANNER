/**
 * Vi Vu Planner — Step 1-3 Interactions, Autocomplete, Geolocation, Mini-Map & Navigation
 */
window.ViVuPlanner = window.ViVuPlanner || {};

// =============================================================================
// 1. Autocomplete & Location Suggestions
// =============================================================================
function getAutocompleteIconSvg(locationType) {
    if (locationType === 'municipality') {
        return '<svg class="h-4 w-4" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="16" height="20" x="4" y="2" rx="2" ry="2"/><path d="M9 22v-4h6v4"/><path d="M8 6h.01"/><path d="M16 6h.01"/><path d="M12 6h.01"/><path d="M12 10h.01"/><path d="M12 14h.01"/><path d="M16 10h.01"/><path d="M16 14h.01"/><path d="M8 10h.01"/><path d="M8 14h.01"/></svg>';
    }
    if (locationType === 'province' || locationType === 'historical_province') {
        return '<svg class="h-4 w-4" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="3 6 9 3 15 6 21 3 21 18 15 21 9 18 3 21"/><line x1="9" x2="9" y1="3" y2="18"/><line x1="15" x2="15" y1="6" y2="21"/></svg>';
    }
    return '<svg class="h-4 w-4" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="3"/></svg>';
}

function getPrecisionHintElement(input) {
    if (!input) return null;
    if (input.id === 'origin-input') return document.getElementById('origin-precision-hint');
    if (input.id === 'destination-input') return document.getElementById('destination-precision-hint');
    return null;
}

function updatePrecisionHint(input, meta = null) {
    const hint = getPrecisionHintElement(input);
    if (!hint) return;
    if (!meta || !meta.hasCoords) {
        hint.hidden = true;
        hint.innerHTML = '';
        hint.classList.remove('is-exact', 'is-approx');
        return;
    }

    const isOrigin = input.id === 'origin-input';
    const targetKey = isOrigin ? 'origin' : 'destination';
    const isExact = Boolean(meta.isExact);
    hint.classList.remove('is-exact', 'is-approx');
    hint.classList.add(isExact ? 'is-exact' : 'is-approx');

    const labelText = meta.source === 'manual_pin'
        ? 'Đã ghim tọa độ thủ công trên bản đồ'
        : (isExact
            ? (meta.precisionLabel || 'Tọa độ chính xác')
            : `${meta.precisionLabel || 'Tọa độ gần đúng'} — kéo ghim để chỉnh`);

    hint.innerHTML = '';
    const span = document.createElement('span');
    span.textContent = isExact ? `✓ ${labelText}` : `! ${labelText}`;
    hint.appendChild(span);

    const adjustBtn = document.createElement('button');
    adjustBtn.type = 'button';
    adjustBtn.className = 'location-precision-action';
    adjustBtn.textContent = 'Chỉnh trên bản đồ';
    adjustBtn.addEventListener('click', () => openStep1MapForTarget(targetKey));
    hint.appendChild(adjustBtn);
    hint.hidden = false;
}

function clearLocationHydration(input, { keepStep1Data = false } = {}) {
    if (!input) return;
    const hadConfirmedCoords = Boolean(input.dataset.lat && input.dataset.lon);
    delete input.dataset.lat;
    delete input.dataset.lon;
    delete input.dataset.adminCode;
    delete input.dataset.locationType;
    delete input.dataset.locationId;
    delete input.dataset.precision;
    delete input.dataset.precisionLabel;
    delete input.dataset.isExact;
    delete input.dataset.confidence;
    delete input.dataset.source;
    delete input.dataset.coordsConfirmed;
    updatePrecisionHint(input, null);

    if (!keepStep1Data && typeof workflowState !== 'undefined' && workflowState?.step1Data) {
        if (input.id === 'origin-input') workflowState.step1Data.origin = null;
        if (input.id === 'destination-input') workflowState.step1Data.destination = null;
    }
    if (hadConfirmedCoords && input.id === 'destination-input') {
        window.dispatchEvent(new CustomEvent('vivu:destination-hydrated', { detail: null }));
    }
    if (hadConfirmedCoords && typeof syncStep1MapMarkersFromInputs === 'function') {
        syncStep1MapMarkersFromInputs({ openIfEmpty: false });
    }
}

function applyAutocompleteSelection(input, dropdown, item) {
    if (!input || !item) return;
    const displayName = item.display_name || item.name || '';
    input.value = displayName;

    const hasCoords = item.lat !== undefined && item.lat !== null && item.lng !== undefined && item.lng !== null &&
        Number.isFinite(Number(item.lat)) && Number.isFinite(Number(item.lng));

    if (hasCoords) {
        input.dataset.lat = String(item.lat);
        input.dataset.lon = String(item.lng);
        input.dataset.coordsConfirmed = 'true';
    } else {
        delete input.dataset.lat;
        delete input.dataset.lon;
        delete input.dataset.coordsConfirmed;
    }
    if (item.admin_code) input.dataset.adminCode = String(item.admin_code);
    if (item.location_type) input.dataset.locationType = String(item.location_type);
    if (item.id) input.dataset.locationId = String(item.id);
    if (item.precision) input.dataset.precision = String(item.precision);
    if (item.precision_label) input.dataset.precisionLabel = String(item.precision_label);
    input.dataset.isExact = item.is_exact ? 'true' : 'false';
    if (item.confidence !== undefined && item.confidence !== null) input.dataset.confidence = String(item.confidence);
    if (item.source) input.dataset.source = String(item.source);

    updatePrecisionHint(input, {
        hasCoords,
        isExact: Boolean(item.is_exact),
        precisionLabel: item.precision_label || '',
        source: item.source || ''
    });

    dropdown.classList.remove('show');
    input.setAttribute('aria-expanded', 'false');

    input.dispatchEvent(new CustomEvent('vivu:autocomplete-selected'));
    input.dataset.suppressAutocomplete = 'true';
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.dispatchEvent(new Event('change', { bubbles: true }));

    if (typeof syncStep1MapMarkersFromInputs === 'function' && hasCoords) {
        syncStep1MapMarkersFromInputs({
            openIfEmpty: Boolean(item.group_key === 'address' || !item.is_exact),
            focusTarget: input.id === 'destination-input' ? 'destination' : 'origin'
        });
    }

    if (input.id === 'destination-input' && hasCoords) {
        window.dispatchEvent(new CustomEvent('vivu:destination-hydrated', {
            detail: { name: displayName, lat: Number(item.lat), lon: Number(item.lng) }
        }));
    }
}

function renderSuggestionItems(input, dropdown, data) {
    dropdown.innerHTML = '';
    dropdown.setAttribute('role', 'listbox');

    const rawItems = Array.isArray(data?.items) && data.items.length
        ? data.items
        : (Array.isArray(data?.suggestions) ? data.suggestions.map((s, idx) => ({
            id: `legacy:${idx}`,
            name: s,
            display_name: s,
            subtitle: '',
            location_type: 'province',
            group_key: 'admin',
            group_label: 'Gợi ý địa điểm',
            lat: null,
            lng: null
        })) : []);

    if (!rawItems.length) {
        dropdown.classList.remove('show');
        input.setAttribute('aria-expanded', 'false');
        return;
    }

    let lastGroupKey = null;
    rawItems.forEach((item, index) => {
        const groupKey = item.group_key || 'other';
        if (item.group_label && groupKey !== lastGroupKey) {
            const header = document.createElement('div');
            header.className = 'autocomplete-group-header';
            header.textContent = item.group_label;
            header.setAttribute('role', 'presentation');
            dropdown.appendChild(header);
            lastGroupKey = groupKey;
        }

        const option = document.createElement('div');
        option.className = 'autocomplete-item';
        option.setAttribute('role', 'option');
        option.setAttribute('aria-selected', 'false');
        option.dataset.index = String(index);

        const iconWrap = document.createElement('span');
        iconWrap.className = 'autocomplete-item-icon';
        iconWrap.innerHTML = getAutocompleteIconSvg(item.location_type);

        const textWrap = document.createElement('span');
        textWrap.className = 'autocomplete-item-text';

        const titleEl = document.createElement('span');
        titleEl.className = 'autocomplete-item-title';
        titleEl.textContent = item.display_name || item.name || '';
        textWrap.appendChild(titleEl);

        if (item.subtitle || groupKey === 'address') {
            const subEl = document.createElement('span');
            subEl.className = 'autocomplete-item-subtitle';
            if (groupKey === 'address') {
                const pill = document.createElement('span');
                pill.className = `autocomplete-precision-pill ${item.is_exact ? 'is-exact' : 'is-approx'}`;
                pill.textContent = item.is_exact ? 'Chính xác' : 'Gần đúng';
                subEl.appendChild(pill);
            }
            if (item.subtitle) {
                const subTxt = document.createElement('span');
                subTxt.textContent = item.subtitle;
                subEl.appendChild(subTxt);
            }
            textWrap.appendChild(subEl);
        }

        option.appendChild(iconWrap);
        option.appendChild(textWrap);

        option.addEventListener('mousedown', function(e) {
            e.preventDefault();
            applyAutocompleteSelection(input, dropdown, item);
        });

        dropdown.appendChild(option);
    });

    if (data?.attribution) {
        const attr = document.createElement('div');
        attr.className = 'autocomplete-attribution';
        attr.textContent = data.attribution;
        dropdown.appendChild(attr);
    }

    dropdown.classList.add('show');
    input.setAttribute('aria-expanded', 'true');
}

function setupAutocomplete(inputId, dropdownId, options = {}) {
    const input = document.getElementById(inputId);
    const dropdown = document.getElementById(dropdownId);

    if (!input || !dropdown) return;

    const context = options.context || (inputId.includes('origin') ? 'departure' : (inputId.includes('destination') ? 'destination' : 'both'));
    const state = {
        debounceTimer: null,
        requestSeq: 0,
        abortController: null,
        activeIndex: -1
    };

    input.setAttribute('role', 'combobox');
    input.setAttribute('aria-autocomplete', 'list');
    input.setAttribute('aria-expanded', 'false');
    input.setAttribute('aria-controls', dropdownId);

    function setActiveOption(nextIndex) {
        const optionNodes = Array.from(dropdown.querySelectorAll('.autocomplete-item'));
        if (!optionNodes.length) {
            state.activeIndex = -1;
            return;
        }
        const wrapped = ((nextIndex % optionNodes.length) + optionNodes.length) % optionNodes.length;
        state.activeIndex = wrapped;
        optionNodes.forEach((node, idx) => {
            const isActive = idx === wrapped;
            node.classList.toggle('is-active', isActive);
            node.setAttribute('aria-selected', isActive ? 'true' : 'false');
            if (isActive) node.scrollIntoView({ block: 'nearest' });
        });
    }

    input.addEventListener('vivu:autocomplete-selected', function() {
        window.clearTimeout(state.debounceTimer);
        state.requestSeq += 1;
        state.activeIndex = -1;
        if (state.abortController) {
            state.abortController.abort();
            state.abortController = null;
        }
    });

    input.addEventListener('input', function(e) {
        if (this.dataset.suppressAutocomplete === 'true') {
            delete this.dataset.suppressAutocomplete;
            return;
        }
        if (e && e.isTrusted) {
            clearLocationHydration(this);
        }
        window.clearTimeout(state.debounceTimer);
        state.activeIndex = -1;
        const query = this.value.trim();

        if (query.length < 2) {
            state.requestSeq += 1;
            if (state.abortController) {
                state.abortController.abort();
                state.abortController = null;
            }
            dropdown.classList.remove('show');
            dropdown.innerHTML = '';
            input.setAttribute('aria-expanded', 'false');
            return;
        }

        state.debounceTimer = window.setTimeout(() => {
            fetchSuggestions(query, input, dropdown, context, state);
        }, 200);
    });

    input.addEventListener('keydown', function(e) {
        if (!dropdown.classList.contains('show')) return;
        const optionNodes = Array.from(dropdown.querySelectorAll('.autocomplete-item'));
        if (!optionNodes.length) return;

        if (e.key === 'ArrowDown') {
            e.preventDefault();
            setActiveOption(state.activeIndex + 1);
        } else if (e.key === 'ArrowUp') {
            e.preventDefault();
            setActiveOption(state.activeIndex <= 0 ? optionNodes.length - 1 : state.activeIndex - 1);
        } else if (e.key === 'Enter' && state.activeIndex >= 0 && optionNodes[state.activeIndex]) {
            e.preventDefault();
            optionNodes[state.activeIndex].dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true }));
        } else if (e.key === 'Escape') {
            dropdown.classList.remove('show');
            input.setAttribute('aria-expanded', 'false');
        }
    });

    input.addEventListener('focus', function() {
        if (dropdown.querySelectorAll('.autocomplete-item').length > 0 && this.value.trim().length >= 2) {
            dropdown.classList.add('show');
            input.setAttribute('aria-expanded', 'true');
        }
    });

    document.addEventListener('click', function(e) {
        if (!input.contains(e.target) && !dropdown.contains(e.target)) {
            dropdown.classList.remove('show');
            input.setAttribute('aria-expanded', 'false');
        }
    });

    window.setTimeout(() => {
        const miniMap = document.getElementById('origin-mini-map');
        if (miniMap && !miniMap.classList.contains('hidden')) {
            miniMap.addEventListener('mousedown', function(e) {
                if (e.target.classList.contains('leaflet-container') ||
                    e.target.closest('.leaflet-pane')) {
                    dropdown.classList.remove('show');
                    input.setAttribute('aria-expanded', 'false');
                }
            }, { once: false });
        }
    }, 500);
}

async function fetchSuggestions(query, input, dropdown, context, state) {
    state.requestSeq += 1;
    const mySeq = state.requestSeq;

    if (state.abortController) {
        state.abortController.abort();
    }
    const controller = new AbortController();
    state.abortController = controller;

    try {
        const url = `/api/v1/locations/suggestions/?q=${encodeURIComponent(query)}&type=${encodeURIComponent(context)}&limit=10`;
        const response = await fetch(url, { signal: controller.signal });
        if (!response.ok) return;
        const data = await response.json();

        // Stale-response guard: ignore out-of-order responses or mismatched input values
        if (mySeq !== state.requestSeq || input.value.trim() !== query) {
            return;
        }
        renderSuggestionItems(input, dropdown, data);
    } catch (error) {
        if (error && error.name === 'AbortError') return;
        console.error('Error fetching suggestions:', error);
    }
}

// =============================================================================
// 2. Origin & Route Preview Mini-Map (Vietnam Bounds)
// =============================================================================
let originMap = null;
let originMarker = null;
let originAccuracyCircle = null;
let destinationMarker = null;
let routePreviewLine = null;
let sovereigntyMarkersAdded = false;
let isUpdatingMapViewport = false;
let isResolvingCurrentLocation = false;
let vietnamMapBoundsCache = null;

const VIETNAM_MIN_ZOOM = 5;
const VIETNAM_DEFAULT_CENTER = [16.2, 106.2];
const VIETNAM_DEFAULT_ZOOM = 5;
const SOVEREIGNTY_MARKERS = [
    {
        coords: [16.5, 112.0],
        text: 'Quần đảo Hoàng Sa <br>(Thành phố Đà Nẵng, Việt Nam)'
    },
    {
        coords: [10.0, 114.3],
        text: 'Quần đảo Trường Sa <br>(Tỉnh Khánh Hòa, Việt Nam)'
    }
];

function getVietnamMapBounds() {
    if (!vietnamMapBoundsCache && typeof L !== 'undefined' && typeof L.latLngBounds === 'function') {
        vietnamMapBoundsCache = L.latLngBounds(
            [6.0, 102.0],
            [24.0, 118.0]
        );
    }
    return vietnamMapBoundsCache;
}

function addSovereigntyMarkers(mapInstance) {
    if (!mapInstance || sovereigntyMarkersAdded) return;

    SOVEREIGNTY_MARKERS.forEach((item) => {
        L.marker(item.coords, {
            interactive: false,
            keyboard: false,
            zIndexOffset: 1000,
            icon: L.divIcon({
                className: 'sovereignty-marker',
                html: `
                    <div class="sovereignty-label">
                        <span class="sovereignty-label__flag">🇻🇳</span>
                        <span>${item.text}</span>
                    </div>
                `,
                iconSize: [216, 48],
                iconAnchor: [108, 24]
            })
        }).addTo(mapInstance);
    });

    sovereigntyMarkersAdded = true;
}

function createRouteMarkerIcon(type, label = '') {
    const palette = type === 'destination'
        ? {
            wrapper: 'travel-route-anchor travel-route-anchor--destination',
            dot: 'travel-route-dot travel-route-dot--destination'
        }
        : {
            wrapper: 'travel-route-anchor travel-route-anchor--origin',
            dot: 'travel-route-dot travel-route-dot--origin'
        };

    const safeLabel = (label || (type === 'destination' ? 'Điểm đến' : 'Điểm đi của bạn'))
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;');

    return L.divIcon({
        className: 'travel-route-marker',
        html: `
            <span class="${palette.wrapper}">
                <span class="${palette.dot}"></span>
                <span>${safeLabel}</span>
            </span>
        `,
        iconSize: [150, 34],
        iconAnchor: type === 'destination' ? [20, 17] : [130, 17],
        popupAnchor: [0, -18]
    });
}

let activePinTarget = 'origin';
let mapPinReverseAbort = null;

function setActivePinTarget(targetKey) {
    activePinTarget = targetKey === 'destination' ? 'destination' : 'origin';
    document.querySelectorAll('.step1-pin-mode-btn').forEach((btn) => {
        const match = btn.dataset.pinTarget === activePinTarget;
        btn.classList.toggle('is-active', match);
        btn.setAttribute('aria-pressed', match ? 'true' : 'false');
    });
}

function openStep1MapForTarget(targetKey = 'origin') {
    setActivePinTarget(targetKey);
    const drawer = document.getElementById('step1-map-drawer');
    if (drawer) drawer.hidden = false;
    const targetInput = document.getElementById(targetKey === 'destination' ? 'destination-input' : 'origin-input');
    const tLat = Number(targetInput?.dataset?.lat);
    const tLon = Number(targetInput?.dataset?.lon);
    const center = Number.isFinite(tLat) && Number.isFinite(tLon) ? [tLat, tLon] : VIETNAM_DEFAULT_CENTER;
    const zoom = Number.isFinite(tLat) && Number.isFinite(tLon) ? 14 : VIETNAM_DEFAULT_ZOOM;
    const map = ensureOriginMap(center, zoom);
    syncStep1MapMarkersFromInputs({ openIfEmpty: true, focusTarget: targetKey });
    if (map && Number.isFinite(tLat) && Number.isFinite(tLon)) {
        setMapViewportSafely(map, () => map.setView([tLat, tLon], 14, { animate: false }));
    }
}

async function handleManualPinMove(targetKey, lat, lon) {
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) return;
    if (lat < 6.5 || lat > 24.0 || lon < 101.8 || lon > 118.0) return;

    const isDest = targetKey === 'destination';
    const input = document.getElementById(isDest ? 'destination-input' : 'origin-input');
    const feedback = document.getElementById('map-pin-feedback');
    if (!input) return;

    input.dataset.lat = lat.toFixed(6);
    input.dataset.lon = lon.toFixed(6);
    input.dataset.source = 'manual_pin';
    input.dataset.precision = 'manual_pin';
    input.dataset.precisionLabel = 'Đã ghim tọa độ thủ công';
    input.dataset.isExact = 'true';
    input.dataset.confidence = '1.0';
    input.dataset.coordsConfirmed = 'true';

    updatePrecisionHint(input, {
        hasCoords: true,
        isExact: true,
        source: 'manual_pin'
    });

    if (feedback) {
        feedback.hidden = false;
        feedback.textContent = `Đang tra địa chỉ cho ghim (${lat.toFixed(4)}, ${lon.toFixed(4)})...`;
    }

    if (mapPinReverseAbort) mapPinReverseAbort.abort();
    mapPinReverseAbort = new AbortController();

    try {
        const resp = await fetch(`/api/v1/locations/reverse-geocode/?lat=${lat}&lon=${lon}`, {
            signal: mapPinReverseAbort.signal
        });
        const data = resp.ok ? await resp.json() : {};
        const resolvedAddr = data.address || data.location || `Vị trí (${lat.toFixed(4)}, ${lon.toFixed(4)})`;

        if (!input.value.trim()) {
            input.value = resolvedAddr;
            input.dispatchEvent(new Event('input', { bubbles: true }));
        }
        input.dispatchEvent(new Event('change', { bubbles: true }));

        if (isDest) {
            window.dispatchEvent(new CustomEvent('vivu:destination-hydrated', {
                detail: { name: input.value.trim() || resolvedAddr, lat, lon }
            }));
        }

        if (feedback) {
            feedback.innerHTML = '';
            const txt = document.createElement('span');
            txt.textContent = `${isDest ? 'Điểm đến' : 'Điểm đi'}: ${resolvedAddr} (${lat.toFixed(4)}, ${lon.toFixed(4)})`;
            feedback.appendChild(txt);

            const applyBtn = document.createElement('button');
            applyBtn.type = 'button';
            applyBtn.className = 'location-precision-action';
            applyBtn.textContent = 'Áp dụng địa chỉ này';
            applyBtn.addEventListener('click', () => {
                input.value = resolvedAddr;
                input.dispatchEvent(new Event('input', { bubbles: true }));
                input.dispatchEvent(new Event('change', { bubbles: true }));
            });
            feedback.appendChild(applyBtn);
        }
    } catch (err) {
        if (err && err.name === 'AbortError') return;
        if (feedback) {
            feedback.textContent = `Đã ghim tọa độ (${lat.toFixed(4)}, ${lon.toFixed(4)}).`;
        }
    }

    syncStep1MapMarkersFromInputs({ openIfEmpty: true, focusTarget: targetKey, preserveViewport: true });
}

function syncStep1MapMarkersFromInputs({ openIfEmpty = false, focusTarget = null, preserveViewport = false } = {}) {
    const originInput = document.getElementById('origin-input');
    const destinationInput = document.getElementById('destination-input');
    const oLat = Number(originInput?.dataset?.lat);
    const oLon = Number(originInput?.dataset?.lon);
    const dLat = Number(destinationInput?.dataset?.lat);
    const dLon = Number(destinationInput?.dataset?.lon);
    const hasOrigin = Boolean(originInput?.dataset?.lat && originInput?.dataset?.lon && Number.isFinite(oLat) && Number.isFinite(oLon));
    const hasDest = Boolean(destinationInput?.dataset?.lat && destinationInput?.dataset?.lon && Number.isFinite(dLat) && Number.isFinite(dLon));

    if (!hasOrigin && !hasDest && !openIfEmpty) {
        if (originMap) {
            if (originMarker) {
                originMap.removeLayer(originMarker);
                originMarker = null;
            }
            resetRoutePreviewLayers();
        }
        return;
    }

    const drawer = document.getElementById('step1-map-drawer');
    if (drawer && openIfEmpty) drawer.hidden = false;
    if (drawer && drawer.hidden) return;

    const initCenter = hasOrigin ? [oLat, oLon] : (hasDest ? [dLat, dLon] : VIETNAM_DEFAULT_CENTER);
    const map = ensureOriginMap(initCenter, (hasOrigin || hasDest) ? 13 : VIETNAM_DEFAULT_ZOOM);
    if (!map) return;

    if (hasOrigin) {
        const oLabel = originInput.value.trim() || 'Điểm xuất phát';
        if (!originMarker) {
            originMarker = L.marker([oLat, oLon], {
                draggable: true,
                icon: createRouteMarkerIcon('origin', oLabel)
            }).addTo(map);
            originMarker.on('dragend', () => {
                const pos = originMarker.getLatLng();
                handleManualPinMove('origin', pos.lat, pos.lng);
            });
        } else {
            originMarker.setLatLng([oLat, oLon]);
            originMarker.setIcon(createRouteMarkerIcon('origin', oLabel));
        }
        originMarker.bindPopup(oLabel);
    } else if (originMarker) {
        map.removeLayer(originMarker);
        originMarker = null;
    }

    resetRoutePreviewLayers();

    if (hasDest) {
        const dLabel = destinationInput.value.trim() || 'Điểm đến';
        destinationMarker = L.marker([dLat, dLon], {
            draggable: true,
            icon: createRouteMarkerIcon('destination', dLabel)
        }).addTo(map);
        destinationMarker.bindPopup(dLabel);
        destinationMarker.on('dragend', () => {
            const pos = destinationMarker.getLatLng();
            handleManualPinMove('destination', pos.lat, pos.lng);
        });
    }

    if (hasOrigin && hasDest) {
        routePreviewLine = L.polyline([[oLat, oLon], [dLat, dLon]], {
            color: '#34d399',
            weight: 4,
            opacity: 0.8,
            lineCap: 'round',
            dashArray: '10, 10',
            className: 'animated-route-line'
        }).addTo(map);
    }

    if (!preserveViewport) {
        if (hasOrigin && hasDest) {
            const routeBounds = L.latLngBounds([[oLat, oLon], [dLat, dLon]]);
            setMapViewportSafely(map, () => {
                map.fitBounds(routeBounds.pad(0.2), { padding: [28, 28], maxZoom: 13, animate: false });
            });
        } else if (focusTarget === 'destination' && hasDest) {
            setMapViewportSafely(map, () => map.setView([dLat, dLon], 14, { animate: false }));
        } else if (hasOrigin) {
            setMapViewportSafely(map, () => map.setView([oLat, oLon], 14, { animate: false }));
        } else if (hasDest) {
            setMapViewportSafely(map, () => map.setView([dLat, dLon], 14, { animate: false }));
        }
    }
}

function setupStep1InteractiveMap() {
    const toggleBtn = document.getElementById('toggle-step1-map-btn');
    const closeBtn = document.getElementById('close-step1-map-btn');
    const drawer = document.getElementById('step1-map-drawer');

    if (toggleBtn && drawer && !toggleBtn.dataset.bound) {
        toggleBtn.dataset.bound = '1';
        toggleBtn.addEventListener('click', () => {
            if (drawer.hidden) {
                openStep1MapForTarget(activePinTarget);
            } else {
                drawer.hidden = true;
            }
        });
    }

    if (closeBtn && drawer && !closeBtn.dataset.bound) {
        closeBtn.dataset.bound = '1';
        closeBtn.addEventListener('click', () => {
            drawer.hidden = true;
        });
    }

    document.querySelectorAll('.step1-pin-mode-btn').forEach((btn) => {
        if (btn.dataset.bound) return;
        btn.dataset.bound = '1';
        btn.addEventListener('click', () => {
            setActivePinTarget(btn.dataset.pinTarget || 'origin');
        });
    });
}

function ensureOriginMap(center = VIETNAM_DEFAULT_CENTER, zoom = VIETNAM_DEFAULT_ZOOM) {
    const drawer = document.getElementById('step1-map-drawer');
    if (drawer) drawer.hidden = false;

    const miniMap = document.getElementById('origin-mini-map');
    if (!miniMap || typeof L === 'undefined') return null;

    miniMap.classList.remove('hidden');
    miniMap.classList.add('visible');
    miniMap.setAttribute('aria-hidden', 'false');

    if (!originMap) {
        const bounds = getVietnamMapBounds();
        originMap = L.map('origin-mini-map', {
            zoomControl: true,
            scrollWheelZoom: true,
            doubleClickZoom: true,
            touchZoom: true,
            boxZoom: false,
            dragging: true,
            minZoom: VIETNAM_MIN_ZOOM,
            maxZoom: 16,
            maxBounds: bounds,
            maxBoundsViscosity: 1.0
        }).setView(center, zoom);

        window.vivuTiles(originMap, { minZoom: VIETNAM_MIN_ZOOM, maxZoom: 16, noWrap: true });

        addSovereigntyMarkers(originMap);

        originMap.on('click', (e) => {
            if (!e || !e.latlng) return;
            handleManualPinMove(activePinTarget, e.latlng.lat, e.latlng.lng);
        });
    }

    setTimeout(() => {
        if (originMap) {
            originMap.invalidateSize();
        }
    }, 100);

    return originMap;
}

function resetRoutePreviewLayers() {
    if (!originMap) return;

    if (routePreviewLine) {
        originMap.removeLayer(routePreviewLine);
        routePreviewLine = null;
    }

    if (destinationMarker) {
        originMap.removeLayer(destinationMarker);
        destinationMarker = null;
    }
}

function setMapViewportSafely(map, callback) {
    if (!map || typeof callback !== 'function') return;
    if (isUpdatingMapViewport) return;

    isUpdatingMapViewport = true;
    try {
        callback();
    } finally {
        window.setTimeout(() => {
            isUpdatingMapViewport = false;
        }, 0);
    }
}

function updateOriginMap(lat, lon, options = {}) {
    const {
        accuracy = 0,
        originLabel = 'Điểm đi hiện tại',
        destination = null
    } = options;

    const map = ensureOriginMap([lat, lon], accuracy > 100 ? 13 : 15);
    if (!map) return;

    if (!originMarker) {
        originMarker = L.marker([lat, lon], {
            draggable: true,
            icon: createRouteMarkerIcon('origin', originLabel)
        }).addTo(map);
        originMarker.on('dragend', () => {
            const pos = originMarker.getLatLng();
            handleManualPinMove('origin', pos.lat, pos.lng);
        });
    } else {
        originMarker.setLatLng([lat, lon]);
        originMarker.setIcon(createRouteMarkerIcon('origin', originLabel));
    }
    originMarker.bindPopup(originLabel);

    if (originAccuracyCircle) {
        map.removeLayer(originAccuracyCircle);
        originAccuracyCircle = null;
    }

    if (accuracy > 0) {
        originAccuracyCircle = L.circle([lat, lon], {
            radius: accuracy,
            color: '#0f766e',
            fillColor: '#14b8a6',
            fillOpacity: 0.12,
            weight: 2
        }).addTo(map);
    }

    resetRoutePreviewLayers();

    if (destination && Number.isFinite(destination.lat) && Number.isFinite(destination.lon)) {
        destinationMarker = L.marker([destination.lat, destination.lon], {
            draggable: true,
            icon: createRouteMarkerIcon('destination', destination.label || 'Điểm đến')
        }).addTo(map);
        destinationMarker.bindPopup(destination.label || 'Điểm đến');
        destinationMarker.on('dragend', () => {
            const pos = destinationMarker.getLatLng();
            handleManualPinMove('destination', pos.lat, pos.lng);
        });

        routePreviewLine = L.polyline([
            [lat, lon],
            [destination.lat, destination.lon]
        ], {
            color: '#34d399',
            weight: 4,
            opacity: 0.8,
            lineCap: 'round',
            dashArray: '10, 10',
            className: 'animated-route-line'
        }).addTo(map);

        const routeBounds = L.latLngBounds([
            [lat, lon],
            [destination.lat, destination.lon]
        ]);
        const vnBounds = getVietnamMapBounds();
        setMapViewportSafely(map, () => {
            map.fitBounds(routeBounds.pad(0.2), {
                padding: [28, 28],
                maxZoom: 12,
                animate: false
            });
            if (vnBounds) {
                map.panInsideBounds(vnBounds, { animate: false });
            }
        });
    } else {
        setMapViewportSafely(map, () => {
            map.setView([lat, lon], accuracy > 100 ? 13 : 15, {
                animate: false
            });
        });
    }
}

function updateRoutePreviewMap(data) {
    if (!data || !data.origin || !data.destination) return;

    const originInput = document.getElementById('origin-input');
    const rawOriginLat = originInput?.dataset.lat;
    const rawOriginLon = originInput?.dataset.lon;
    const preferredOriginLat = rawOriginLat !== undefined && rawOriginLat !== '' ? Number(rawOriginLat) : NaN;
    const preferredOriginLon = rawOriginLon !== undefined && rawOriginLon !== '' ? Number(rawOriginLon) : NaN;

    const originLat = Number.isFinite(preferredOriginLat) ? preferredOriginLat : Number(data.origin.latitude);
    const originLon = Number.isFinite(preferredOriginLon) ? preferredOriginLon : Number(data.origin.longitude);
    const destinationLat = Number(data.destination.latitude);
    const destinationLon = Number(data.destination.longitude);

    if (!Number.isFinite(originLat) || !Number.isFinite(originLon) || !Number.isFinite(destinationLat) || !Number.isFinite(destinationLon)) {
        return;
    }

    updateOriginMap(originLat, originLon, {
        accuracy: 0,
        originLabel: data.origin.name || 'Điểm đi',
        destination: {
            lat: destinationLat,
            lon: destinationLon,
            label: data.destination.name || 'Điểm đến'
        }
    });
}

// =============================================================================
// 3. Geolocation Handler
// =============================================================================
async function handleCurrentLocation() {
    const btn = document.getElementById('use-current-location-btn');
    const statusSpan = document.getElementById('location-status');
    const originInput = document.getElementById('origin-input');
    const chip = document.getElementById('detected-chip');
    const addressSpan = document.getElementById('detected-address');

    if (!btn || !originInput || !statusSpan || isResolvingCurrentLocation) return;

    isResolvingCurrentLocation = true;

    btn.disabled = true;
    const btnText = btn.querySelector('.btn-text');
    const originalBtnText = btnText ? btnText.textContent : 'Dùng vị trí hiện tại';
    if (btnText) btnText.textContent = 'Đang xác định vị trí...';
    statusSpan.textContent = 'Trình duyệt sẽ yêu cầu quyền truy cập vị trí để dùng điểm đi hiện tại.';
    statusSpan.style.color = '#475569';

    try {
        if (!navigator.geolocation) {
            throw new Error('Trình duyệt không hỗ trợ định vị. Vui lòng nhập thủ công.');
        }

        navigator.geolocation.getCurrentPosition(async (position) => {
            const lat = position.coords.latitude;
            const lon = position.coords.longitude;
            const accuracy = position.coords.accuracy || 0;

            try {
                const response = await fetch(`/api/v1/locations/reverse-geocode/?lat=${lat}&lon=${lon}`);
                const data = await response.json();

                let displayAddress = '';
                if (data.status === 'success' && data.address) {
                    displayAddress = data.address;
                } else if (data.location) {
                    displayAddress = data.location;
                } else {
                    displayAddress = `Vị trí (${lat.toFixed(4)}, ${lon.toFixed(4)})`;
                }

                const accuracyText = accuracy > 0 ? ` • ±${Math.round(accuracy)}m` : '';
                if (addressSpan) {
                    addressSpan.textContent = `${displayAddress}${accuracyText}`;
                }
                if (chip) {
                    chip.classList.remove('hidden');
                }

                originInput.dataset.lat = String(lat);
                originInput.dataset.lon = String(lon);

                const destinationInput = document.getElementById('destination-input');
                const destinationLat = Number(destinationInput?.dataset.lat);
                const destinationLon = Number(destinationInput?.dataset.lon);
                const hasDestinationGeo = Number.isFinite(destinationLat) && Number.isFinite(destinationLon);

                updateOriginMap(lat, lon, {
                    accuracy,
                    originLabel: displayAddress,
                    destination: hasDestinationGeo ? {
                        lat: destinationLat,
                        lon: destinationLon,
                        label: destinationInput?.value || 'Điểm đến'
                    } : null
                });

                statusSpan.textContent = 'Đã lấy vị trí hiện tại. Bạn có thể xác nhận để dùng làm điểm đi.';
                statusSpan.style.color = '#0f766e';
            } catch (error) {
                console.error('Error in reverse geocoding:', error);
                statusSpan.textContent = 'Không thể tra địa chỉ từ vị trí hiện tại. Vui lòng thử lại.';
                statusSpan.style.color = '#dc2626';
            } finally {
                isResolvingCurrentLocation = false;
                btn.disabled = false;
                if (btnText) btnText.textContent = originalBtnText;
            }
        }, (error) => {
            console.error('Geolocation error:', error);
            let errorMessage = 'Không thể xác định vị trí.';
            if (error.code === 1) {
                errorMessage = 'Bạn đã từ chối quyền truy cập vị trí. Vui lòng cho phép hoặc nhập thủ công.';
            } else if (error.code === 2) {
                errorMessage = 'Không thể xác định vị trí. Vui lòng kiểm tra kết nối hoặc GPS.';
            } else if (error.code === 3) {
                errorMessage = 'Hết thời gian chờ khi lấy vị trí hiện tại.';
            }

            statusSpan.textContent = errorMessage;
            statusSpan.style.color = '#dc2626';
            isResolvingCurrentLocation = false;
            btn.disabled = false;
            if (btnText) btnText.textContent = originalBtnText;
            originInput.focus();
        }, {
            enableHighAccuracy: true,
            timeout: 10000,
            maximumAge: 60000
        });
    } catch (error) {
        console.error('Error in handleCurrentLocation:', error);
        statusSpan.textContent = `Đã xảy ra lỗi: ${error.message}`;
        statusSpan.style.color = '#dc2626';
        isResolvingCurrentLocation = false;
        btn.disabled = false;
        if (btnText) btnText.textContent = originalBtnText;
    }
}

// =============================================================================
// 4. Live Step 1–4 API Handlers & Navigation
// =============================================================================
async function handleStep1Submit(e) {
    e.preventDefault();

    const originInput = document.getElementById('origin-input');
    const destinationInput = document.getElementById('destination-input');
    const origin = originInput ? originInput.value.trim() : '';
    const destination = destinationInput ? destinationInput.value.trim() : '';

    if (!origin || origin.length < 2) {
        showError('Vui lòng nhập điểm xuất phát (ít nhất 2 ký tự).');
        if (originInput) originInput.focus();
        return;
    }

    if (!destination || destination.length < 2) {
        showError('Vui lòng nhập điểm đến (ít nhất 2 ký tự).');
        if (destinationInput) destinationInput.focus();
        return;
    }

    const submitBtn = e.target.querySelector('button[type="submit"]');
    const originalText = submitBtn ? submitBtn.innerHTML : 'Tiếp tục';
    const resultDiv = document.getElementById('step1-result');

    if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.innerHTML = '<span class="loading-spinner"></span> Đang kiểm tra...';
    }

    if (resultDiv) {
        resultDiv.innerHTML = '';
        resultDiv.style.display = 'none';
    }

    try {
        const waypoints = typeof getStep1Waypoints === 'function' ? getStep1Waypoints() : [];
        const payload = { origin, destination, waypoints };
        const oLat = Number(originInput?.dataset?.lat);
        const oLon = Number(originInput?.dataset?.lon);
        if (originInput?.dataset?.lat && originInput?.dataset?.lon && Number.isFinite(oLat) && Number.isFinite(oLon)) {
            payload.origin_coords = { lat: oLat, lng: oLon };
            payload.origin_meta = {
                precision: originInput.dataset.precision || '',
                is_exact: originInput.dataset.isExact === 'true',
                confidence: Number(originInput.dataset.confidence || 0.9),
                source: originInput.dataset.source || ''
            };
        }
        const dLat = Number(destinationInput?.dataset?.lat);
        const dLon = Number(destinationInput?.dataset?.lon);
        if (destinationInput?.dataset?.lat && destinationInput?.dataset?.lon && Number.isFinite(dLat) && Number.isFinite(dLon)) {
            payload.destination_coords = { lat: dLat, lng: dLon };
            payload.destination_meta = {
                precision: destinationInput.dataset.precision || '',
                is_exact: destinationInput.dataset.isExact === 'true',
                confidence: Number(destinationInput.dataset.confidence || 0.9),
                source: destinationInput.dataset.source || ''
            };
        }

        const response = await fetch('/api/v1/travel-plans/step1/', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': getCookie('csrftoken')
            },
            body: JSON.stringify(payload)
        });

        await guardProtectedResponse(response);
        const data = await parseJsonResponse(response, 'Phản hồi bước 1 không hợp lệ.');

        if (response.ok && data.status === 'success') {
            if (originInput && data.origin) {
                if ((!originInput.dataset.lat || originInput.dataset.lat === '') && data.origin.latitude !== undefined && data.origin.latitude !== null) {
                    originInput.dataset.lat = String(data.origin.latitude);
                }
                if ((!originInput.dataset.lon || originInput.dataset.lon === '') && data.origin.longitude !== undefined && data.origin.longitude !== null) {
                    originInput.dataset.lon = String(data.origin.longitude);
                }
            }

            if (destinationInput && data.destination) {
                destinationInput.dataset.lat = data.destination.latitude ?? '';
                destinationInput.dataset.lon = data.destination.longitude ?? '';
            }

            workflowState.step1Data = data;
            displayStep1Result(data);
            updateRoutePreviewMap(data);

            window.setTimeout(() => {
                goToStep(2);
            }, 800);
            return;
        }

        const errorMsg = data.error || 'Không thể xử lý yêu cầu.';
        showError(errorMsg);
    } catch (error) {
        if (isProtectedFlowError(error)) {
            return;
        }
        console.error('Step 1 error:', error);
        showError(error.message || 'Lỗi kết nối. Vui lòng kiểm tra kết nối mạng và thử lại.');
    } finally {
        if (submitBtn) {
            submitBtn.disabled = false;
            submitBtn.innerHTML = originalText;
        }
    }
}

async function handleStep2Submit(e) {
    e.preventDefault();
    e.stopPropagation();

    const startDateInput = document.getElementById('start-date');
    const startDateValue = startDateInput ? startDateInput.value : '';
    const startDate = normalizeDateToIso(startDateValue);
    const days = parseInt(document.getElementById('days').value, 10);
    const travelers = parseInt(document.getElementById('travelers').value, 10);
    const rawChildren = parseInt(document.getElementById('children-count')?.value || '0', 10);
    const childrenCount = Math.min(Math.max(0, travelers - 1), Math.max(0, Number.isFinite(rawChildren) ? rawChildren : 0));
    const preferredTransport = document.getElementById('preferred-transport')?.value || 'auto';
    const travelStyle = document.getElementById('travel-style').value;

    if (!startDate || !days || !travelers || !travelStyle) {
        showErrorModal('Vui lòng điền đầy đủ thông tin');
        return false;
    }
    if (days < 1) {
        showErrorModal('Số ngày phải lớn hơn 0');
        return false;
    }
    if (days > 14) {
        showErrorModal('Hệ thống hiện hỗ trợ tối đa 14 ngày cho mỗi lịch trình để đảm bảo chất lượng địa điểm và tốc độ xử lý.');
        return false;
    }
    if (travelers < 1) {
        showErrorModal('Số người phải lớn hơn 0');
        return false;
    }
    if (travelers > 20) {
        showErrorModal('Số người không được vượt quá 20 người (tương ứng với 1 gia đình)');
        return false;
    }

    const submitBtn = e.target.querySelector('button[type="submit"]');
    const originalText = submitBtn ? submitBtn.innerHTML : '';
    if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.innerHTML = '<span class="loading-spinner"></span> Đang tải...';
    }

    try {
        const response = await fetch('/api/v1/travel-plans/step2/', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': getCookie('csrftoken')
            },
            body: JSON.stringify({
                origin: workflowState.step1Data.origin.name,
                destination: workflowState.step1Data.destination.name,
                start_date: startDate,
                days,
                travelers,
                children_count: childrenCount,
                preferred_transport: preferredTransport
            })
        });

        await guardProtectedResponse(response);
        const data = await parseJsonResponse(response, 'Phản hồi bước 2 không hợp lệ.');

        if (response.ok && data.status === 'success') {
            workflowState.step2Data = {
                ...data,
                start_date: startDate,
                days,
                travelers,
                children_count: childrenCount,
                preferred_transport: preferredTransport,
                travel_style: travelStyle
            };
            displayStep2Result(data);
            window.setTimeout(() => {
                goToStep(3);
            }, 800);
            return true;
        }

        showErrorModal(`Lỗi: ${data.error || 'Không thể xử lý yêu cầu'}`);
        return false;
    } catch (error) {
        if (isProtectedFlowError(error)) {
            return false;
        }
        console.error('Step 2 error:', error);
        showErrorModal(error.message || 'Lỗi kết nối. Vui lòng thử lại.');
        return false;
    } finally {
        if (submitBtn) {
            submitBtn.disabled = false;
            submitBtn.innerHTML = originalText;
        }
    }
}

async function loadTravelStyles() {
    const travelStyleSelect = document.getElementById('travel-style');
    const smallText = travelStyleSelect ? travelStyleSelect.parentElement.querySelector('small') : null;

    if (!travelStyleSelect) return;

    try {
        const response = await fetch('/api/v1/travel-styles/', {
            method: 'GET',
            headers: {
                'Content-Type': 'application/json'
            }
        });

        const data = await response.json();

        if (response.ok && data.styles) {
            travelStyleSelect.innerHTML = '';

            const styleIcons = {
                'budget': '💰',
                'standard': '⭐',
                'luxury': '✨',
                'adventure': '🏔️',
                'cultural': '🏛️',
                'gastronomy': '🍽️',
                'eco': '🌱',
                'wellness': '🧘',
                'family': '👨‍👩‍👧‍👦',
                'romantic': '💕',
                'slow': '🐌',
                'digital_nomad': '💻',
                'shop_leisure': '🛍️',
                'photography': '📸',
                'religious': '🕉️',
                'festival': '🎉',
                'extreme': '⚡'
            };

            const coreStyles = ['budget', 'standard', 'luxury'];
            const extendedStyles = data.styles.filter(s => !coreStyles.includes(s.value));

            coreStyles.forEach(value => {
                const style = data.styles.find(s => s.value === value);
                if (style) {
                    const option = document.createElement('option');
                    option.value = style.value;
                    option.textContent = `${styleIcons[style.value] || '⭐'} ${style.name}`;
                    if (style.value === 'standard') option.selected = true;
                    travelStyleSelect.appendChild(option);
                }
            });

            const separator = document.createElement('option');
            separator.disabled = true;
            separator.textContent = '───────────';
            travelStyleSelect.appendChild(separator);

            extendedStyles.forEach(style => {
                const option = document.createElement('option');
                option.value = style.value;
                option.textContent = `${styleIcons[style.value] || '⭐'} ${style.name}`;
                travelStyleSelect.appendChild(option);
            });

            if (smallText) {
                smallText.style.display = 'none';
            }

            travelStyleSelect.dispatchEvent(new Event('travel-styles:loaded', { bubbles: true }));
            travelStyleSelect.dispatchEvent(new Event('change', { bubbles: true }));
        } else if (smallText) {
            smallText.textContent = 'Sử dụng phong cách cơ bản';
            smallText.style.color = 'var(--color-gray-500)';
        }
    } catch (error) {
        console.error('Error loading travel styles:', error);
        if (smallText) {
            smallText.textContent = 'Sử dụng phong cách cơ bản';
            smallText.style.color = 'var(--color-gray-500)';
        }
    }
}

async function loadStep3() {
    const resultDiv = document.getElementById('step3-result');
    const continueBtn = document.getElementById('step3-continue');

    if (!resultDiv) {
        return;
    }

    resultDiv.innerHTML = `
        <div class="step3-shell">
            <div class="step3-grid">
                ${renderStepPanel({
                    icon: 'fa-solid fa-wallet',
                    title: 'Bức tranh ngân sách',
                    subtitle: 'Vi Vu đang phân tích các nhóm chi phí cốt lõi cho chuyến đi của bạn.',
                    content: '<div class="loading-line lg"></div><div class="loading-line md" style="margin-top:0.85rem;"></div><div class="loading-line sm" style="margin-top:0.85rem;"></div>'
                })}
                ${renderStepPanel({
                    icon: 'fa-solid fa-hotel',
                    title: 'Khách sạn được tuyển chọn',
                    subtitle: 'Danh sách lưu trú đang được xếp theo mức phù hợp với lịch trình và phong cách.',
                    content: '<div class="loading-line lg"></div><div class="loading-line md" style="margin-top:0.85rem;"></div><div class="loading-line sm" style="margin-top:0.85rem;"></div>'
                })}
            </div>
        </div>
    `;

    try {
        const response = await fetch('/api/v1/travel-plans/step3/', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': getCookie('csrftoken')
            },
            body: JSON.stringify({
                origin: workflowState.step1Data.origin.name,
                destination: workflowState.step1Data.destination.name,
                start_date: workflowState.step2Data.start_date,
                days: workflowState.step2Data.days,
                travelers: workflowState.step2Data.travelers,
                children_count: workflowState.step2Data.children_count || 0,
                preferred_transport: workflowState.step2Data.preferred_transport || 'auto',
                waypoints: typeof getStep1Waypoints === 'function' ? getStep1Waypoints() : (workflowState.step1Data?.waypoints || []),
                travel_style: workflowState.step2Data.travel_style,
                rooms: 1
            })
        });

        await guardProtectedResponse(response);
        const data = await parseJsonResponse(response, 'Phản hồi bước 3 không hợp lệ.');

        if (response.ok && data.status === 'success') {
            workflowState.step3Data = data;
            displayStep3Result(data);
            if (continueBtn) {
                continueBtn.disabled = false;
                continueBtn.setAttribute('aria-disabled', 'false');
            }
            return;
        }

        resultDiv.innerHTML = renderEmptyState(`Không thể tải dữ liệu bước 3: ${data.error || 'Vui lòng thử lại.'}`);
    } catch (error) {
        if (isProtectedFlowError(error)) {
            resultDiv.innerHTML = renderEmptyState('Vui lòng đăng nhập để tiếp tục phân tích ngân sách và lưu trú.');
            return;
        }
        console.error('Step 3 error:', error);
        resultDiv.innerHTML = renderEmptyState(error.message || 'Lỗi kết nối khi tải ngân sách và khách sạn. Vui lòng thử lại.');
    }
}

function selectHotel(index) {
    document.querySelectorAll('.hotel-card').forEach(card => {
        card.classList.remove('selected');
    });

    const card = document.querySelector(`[data-hotel-index="${index}"]`);
    if (card) {
        card.classList.add('selected');
        workflowState.step3Data.selected_hotel = workflowState.step3Data.hotels[index];
    }
}

async function requestStep4Plan(payload) {
    const response = await fetch('/api/v1/travel-plans/step4/', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': getCookie('csrftoken')
        },
        body: JSON.stringify(payload)
    });

    await guardProtectedResponse(response);

    let data;
    try {
        data = await parseJsonResponse(response, 'Phản hồi từ bộ tạo lịch trình không phải JSON hợp lệ.');
    } catch (error) {
        return buildSafeFallbackStep4Data(payload, error.message);
    }

    if (response.ok && data.status === 'success') {
        return data;
    }

    const errorMessage = data?.error || 'Không thể tạo lịch trình tổng quan.';
    console.error('Step 4 API error:', errorMessage, data);
    return buildSafeFallbackStep4Data(payload, errorMessage);
}

async function loadStep4() {
    const resultDiv = document.getElementById('step4-result');
    const createBtn = document.getElementById('step4-create');

    if (!resultDiv) {
        return;
    }

    resultDiv.innerHTML = renderStep4LoadingState(
        'Vi Vu đang dựng blueprint',
        'Bản xem trước được tạo từ dữ liệu chi phí, hoạt động và gợi ý di chuyển trước khi bạn kích hoạt luồng SSE hoàn chỉnh.'
    );

    try {
        const payload = buildStep4GenerationPayload();
        const data = await requestStep4Plan(payload);
        workflowState.step4Data = data;
        displayStep4Result(data);
        if (createBtn) {
            createBtn.disabled = false;
            createBtn.setAttribute('aria-disabled', 'false');
        }
    } catch (error) {
        if (isProtectedFlowError(error)) {
            resultDiv.innerHTML = renderEmptyState('Vui lòng đăng nhập để xem blueprint và tạo lịch trình AI.');
            if (createBtn) {
                createBtn.disabled = true;
                createBtn.setAttribute('aria-disabled', 'true');
            }
            return;
        }

        console.error('Step 4 error:', error);
        const fallbackData = buildSafeFallbackStep4Data(
            buildStep4GenerationPayload(),
            error.message || 'Không thể kết nối tới bộ tạo lịch trình. Hệ thống đã dựng bản xem trước an toàn để bạn tiếp tục.'
        );
        workflowState.step4Data = fallbackData;
        displayStep4Result(fallbackData);
        if (createBtn) {
            createBtn.disabled = false;
            createBtn.setAttribute('aria-disabled', 'false');
        }
    }
}

function goToStep(step) {
    document.querySelectorAll('.step-content').forEach(content => {
        content.classList.remove('active');
    });

    const targetStep = document.getElementById(`step-${step}`);
    if (targetStep) {
        targetStep.classList.add('active');
    }

    document.querySelectorAll('.step-item').forEach((item, index) => {
        const stepNum = index + 1;
        item.classList.remove('active', 'completed');

        if (stepNum < step) {
            item.classList.add('completed');
        } else if (stepNum === step) {
            item.classList.add('active');
        }
    });

    workflowState.currentStep = step;

    const workflowMain = document.querySelector('.workflow-main');
    if (workflowMain) {
        if (step === 4 && workflowState.step4Data?.plan) {
            workflowMain.classList.add('is-step4-workspace');
        } else {
            workflowMain.classList.remove('is-step4-workspace');
        }
    }

    if (step === 3 && !workflowState.step3Data) {
        loadStep3();
    } else if (step === 4 && !workflowState.step4Data) {
        loadStep4();
    }
}

let _waypointSeq = 0;

function getStep1Waypoints() {
    const container = document.getElementById('waypoints-container');
    if (!container) return [];
    return Array.from(container.querySelectorAll('input[data-waypoint-input]'))
        .map((inp) => inp.value.trim())
        .filter((val) => val.length > 0)
        .slice(0, 3);
}

function syncWaypointControls() {
    const container = document.getElementById('waypoints-container');
    const addBtn = document.getElementById('add-waypoint-btn');
    const limitNote = document.getElementById('waypoint-limit-note');
    if (!container) return;
    const count = container.querySelectorAll('.s1-waypoint-row').length;
    container.hidden = count === 0;
    if (addBtn) addBtn.disabled = count >= 3;
    if (limitNote) limitNote.hidden = count < 3;
}

function addStep1Waypoint(initialValue = '') {
    const container = document.getElementById('waypoints-container');
    if (!container) return;
    if (container.querySelectorAll('.s1-waypoint-row').length >= 3) return;
    _waypointSeq += 1;
    const idx = _waypointSeq;
    const inputId = `waypoint-input-${idx}`;
    const dropdownId = `waypoint-autocomplete-${idx}`;

    const row = document.createElement('div');
    row.className = 's1-waypoint-row location-field-card min-w-0 space-y-1';
    row.innerHTML = `
        <div class="flex items-center justify-between gap-2">
            <label for="${inputId}" class="text-[11px] font-semibold uppercase tracking-[0.06em] text-[var(--text-muted)]">Điểm dừng trung gian</label>
            <button type="button" class="text-[11px] font-medium text-[var(--text-muted)] hover:text-rose-500" data-remove-wp>Xóa</button>
        </div>
        <div class="field-input-shell">
            <div class="relative z-20 flex-1 min-w-0">
                <input type="text" id="${inputId}" data-waypoint-input placeholder="VD: Đà Lạt, Pleiku..." autocomplete="off" value="${escapeHtml(initialValue)}">
                <div id="${dropdownId}" class="autocomplete-dropdown"></div>
            </div>
        </div>
    `;
    row.querySelector('[data-remove-wp]')?.addEventListener('click', () => {
        row.remove();
        syncWaypointControls();
    });
    container.appendChild(row);
    setupAutocomplete(inputId, dropdownId, { role: 'destination' });
    syncWaypointControls();
}

function setStep1Waypoints(list) {
    const container = document.getElementById('waypoints-container');
    if (!container) return;
    container.innerHTML = '';
    (Array.isArray(list) ? list : []).slice(0, 3).forEach((w) => addStep1Waypoint(w));
    syncWaypointControls();
}

function syncDaysExtendedHint() {
    const daysEl = document.getElementById('days');
    const hintEl = document.getElementById('days-extended-hint');
    if (!daysEl || !hintEl) return;
    const val = parseInt(daysEl.value, 10);
    hintEl.classList.toggle('hidden', !Number.isFinite(val) || val <= 7);
}

document.addEventListener('DOMContentLoaded', () => {
    const addWpBtn = document.getElementById('add-waypoint-btn');
    if (addWpBtn) {
        addWpBtn.addEventListener('click', () => addStep1Waypoint(''));
    }
    const daysEl = document.getElementById('days');
    if (daysEl) {
        daysEl.addEventListener('input', syncDaysExtendedHint);
        daysEl.addEventListener('change', syncDaysExtendedHint);
        syncDaysExtendedHint();
    }
    document.querySelectorAll('.step2-stepper-btn[data-step-target="days"]').forEach((btn) => {
        btn.addEventListener('click', () => setTimeout(syncDaysExtendedHint, 0));
    });
});

// =============================================================================
// 5. Namespace & Global Exports
// =============================================================================
Object.assign(window.ViVuPlanner, {
    getStep1Waypoints,
    addStep1Waypoint,
    setStep1Waypoints,
    setupAutocomplete,
    fetchSuggestions,
    getVietnamMapBounds,
    addSovereigntyMarkers,
    createRouteMarkerIcon,
    ensureOriginMap,
    resetRoutePreviewLayers,
    setMapViewportSafely,
    updateOriginMap,
    updateRoutePreviewMap,
    handleCurrentLocation,
    handleStep1Submit,
    handleStep2Submit,
    loadTravelStyles,
    loadStep3,
    selectHotel,
    requestStep4Plan,
    loadStep4,
    goToStep
});

window.goToStep = goToStep;
window.selectHotel = selectHotel;
