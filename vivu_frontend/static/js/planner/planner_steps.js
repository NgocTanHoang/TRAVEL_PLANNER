/**
 * Vi Vu Planner — Step 1-3 Interactions, Autocomplete, Geolocation, Mini-Map & Navigation
 */
window.ViVuPlanner = window.ViVuPlanner || {};

// =============================================================================
// 1. Autocomplete & Location Suggestions
// =============================================================================
function setupAutocomplete(inputId, dropdownId) {
    const input = document.getElementById(inputId);
    const dropdown = document.getElementById(dropdownId);

    if (!input || !dropdown) return;

    let debounceTimer;

    input.addEventListener('input', function() {
        clearTimeout(debounceTimer);
        const query = this.value.trim();

        if (query.length < 2) {
            dropdown.classList.remove('show');
            return;
        }

        debounceTimer = setTimeout(() => {
            fetchSuggestions(query, dropdown);
        }, 300);
    });

    input.addEventListener('focus', function() {
        if (dropdown.children.length > 0) {
            dropdown.classList.add('show');
        }
    });

    // Close dropdown when clicking outside
    document.addEventListener('click', function(e) {
        if (!input.contains(e.target) && !dropdown.contains(e.target)) {
            dropdown.classList.remove('show');
        }
    });

    // Close dropdown when clicking on map or map controls
    setTimeout(() => {
        const miniMap = document.getElementById('origin-mini-map');
        if (miniMap && !miniMap.classList.contains('hidden')) {
            miniMap.addEventListener('mousedown', function(e) {
                if (e.target.classList.contains('leaflet-container') ||
                    e.target.closest('.leaflet-pane')) {
                    dropdown.classList.remove('show');
                }
            }, { once: false });
        }
    }, 500);
}

async function fetchSuggestions(query, dropdown) {
    try {
        const response = await fetch(`/api/v1/locations/suggestions/?q=${encodeURIComponent(query)}&type=both&limit=10`);
        const data = await response.json();

        dropdown.innerHTML = '';

        if (data.suggestions && data.suggestions.length > 0) {
            data.suggestions.forEach(suggestion => {
                const item = document.createElement('div');
                item.className = 'autocomplete-item';
                item.textContent = suggestion;
                item.addEventListener('click', function() {
                    const input = dropdown.previousElementSibling;
                    if (input && input.tagName === 'INPUT') {
                        input.value = suggestion;
                    } else {
                        const container = dropdown.parentElement;
                        const innerInput = container ? container.querySelector('input') : null;
                        if (innerInput) innerInput.value = suggestion;
                    }
                    dropdown.classList.remove('show');
                });
                dropdown.appendChild(item);
            });
            dropdown.classList.add('show');
        }
    } catch (error) {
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

function ensureOriginMap(center = VIETNAM_DEFAULT_CENTER, zoom = VIETNAM_DEFAULT_ZOOM) {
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
            icon: createRouteMarkerIcon('origin', originLabel)
        }).addTo(map);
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
            icon: createRouteMarkerIcon('destination', destination.label || 'Điểm đến')
        }).addTo(map);
        destinationMarker.bindPopup(destination.label || 'Điểm đến');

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
        const response = await fetch('/api/v1/travel-plans/step1/', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': getCookie('csrftoken')
            },
            body: JSON.stringify({ origin, destination })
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
        showErrorModal('Số ngày không được vượt quá 14 ngày');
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
                travelers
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

// =============================================================================
// 5. Namespace & Global Exports
// =============================================================================
Object.assign(window.ViVuPlanner, {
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
