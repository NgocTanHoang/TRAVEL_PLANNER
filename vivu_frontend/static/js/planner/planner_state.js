/**
 * Vi Vu Planner — State, Constants, Auth Guards & Landing Intent Hydration
 */
window.ViVuPlanner = window.ViVuPlanner || {};

// =============================================================================
// 1. Global Workflow State & Constants
// =============================================================================
const workflowState = {
    currentStep: 1,
    step1Data: null,
    step2Data: null,
    step3Data: null,
    step4Data: null,
    landingIntent: null,
    activeStream: null,
    postStreamReconnectTimer: null,
    authRedirectPending: false,
    streamedDayKeys: new Set(),
    streamedProgressKeys: new Set()
};

const LANDING_INTENT_KEY = 'vivu-landing-intent';
const ACTIVE_TRAVEL_STREAM_STORAGE_KEY = 'vivu-active-travel-stream';
const AUTH_REQUIRED_MESSAGE = 'Vui lòng đăng nhập để sử dụng tính năng này.';
const ACCESS_DENIED_MESSAGE = 'Bạn không có quyền sử dụng tính năng này.';
const STREAM_FAILURE_MESSAGE = 'Hệ thống AI gặp sự cố. Vui lòng thử lại.';
const LOGIN_PATH = '/accounts/login/';

// =============================================================================
// 2. Formatting, Cookie & Response Utilities
// =============================================================================
function escapeHtml(value) {
    return String(value ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

function formatCurrency(amount) {
    // Format số với dấu phẩy ngăn cách hàng nghìn, không có đơn vị (đã có VND ở nơi gọi)
    return new Intl.NumberFormat('vi-VN').format(Math.round(amount || 0));
}

function getCookie(name) {
    let cookieValue = null;
    if (document.cookie && document.cookie !== '') {
        const cookies = document.cookie.split(';');
        for (let i = 0; i < cookies.length; i++) {
            const cookie = cookies[i].trim();
            if (cookie.substring(0, name.length + 1) === (name + '=')) {
                cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
                break;
            }
        }
    }
    return cookieValue;
}

function normalizeDateToIso(dateValue) {
    const raw = String(dateValue || '').trim();
    if (!raw) return '';
    if (/^\d{4}-\d{2}-\d{2}$/.test(raw)) return raw;

    const vnMatch = raw.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/);
    if (!vnMatch) return raw;

    const [, day, month, year] = vnMatch;
    return `${year}-${month.padStart(2, '0')}-${day.padStart(2, '0')}`;
}

function formatIsoDateForDisplay(isoDate) {
    if (!isoDate || !/^\d{4}-\d{2}-\d{2}$/.test(String(isoDate))) {
        return '';
    }

    const [year, month, day] = String(isoDate).split('-');
    return `${day}/${month}/${year}`;
}

function getNumericDatasetValue(element, key, fallbackValue = null) {
    const rawValue = element?.dataset?.[key];
    const numericValue = rawValue === undefined || rawValue === '' ? Number.NaN : Number(rawValue);
    return Number.isFinite(numericValue) ? numericValue : fallbackValue;
}

async function parseJsonResponse(response, defaultErrorMessage = 'Phản hồi từ hệ thống AI không hợp lệ.') {
    const rawText = await response.text();
    if (!rawText.trim()) {
        return {};
    }

    try {
        return JSON.parse(rawText);
    } catch (error) {
        console.error('JSON parse error:', error, rawText);
        throw new Error(defaultErrorMessage);
    }
}

// =============================================================================
// 3. Protected API Auth Guards
// =============================================================================
function buildProtectedApiError(message, status) {
    const error = new Error(message);
    error.httpStatus = status;
    error.isAuthFailure = status === 401;
    error.isAccessDenied = status === 403;
    return error;
}

function redirectToIdentityPortal(message = AUTH_REQUIRED_MESSAGE) {
    showErrorModal(message);
    if (workflowState.authRedirectPending) {
        return;
    }

    workflowState.authRedirectPending = true;
    const next = encodeURIComponent(window.location.pathname + window.location.search + window.location.hash);
    window.setTimeout(() => {
        window.location.assign(`${LOGIN_PATH}?next=${next}`);
    }, 1000);
}

async function guardProtectedResponse(response, message401 = AUTH_REQUIRED_MESSAGE) {
    if (response.status === 401) {
        redirectToIdentityPortal(message401);
        throw buildProtectedApiError(message401, 401);
    }

    if (response.status === 403) {
        showErrorModal(ACCESS_DENIED_MESSAGE);
        throw buildProtectedApiError(ACCESS_DENIED_MESSAGE, 403);
    }

    return response;
}

function isProtectedFlowError(error) {
    return Boolean(error?.isAuthFailure || error?.isAccessDenied);
}

// =============================================================================
// 4. Error & Modal Feedback Helpers
// =============================================================================
function showError(message) {
    const resultDiv = document.getElementById('step1-result');
    if (resultDiv) {
        resultDiv.innerHTML = `
            <div style="background: #fee2e2; border: 2px solid #dc2626; border-radius: 12px; padding: 1rem; margin-top: 1rem; color: #991b1b;">
                <strong>⚠️ Lỗi:</strong> ${message}
                <div style="margin-top: 0.5rem; font-size: 0.9rem;">
                    <strong>Gợi ý:</strong>
                    <ul style="margin: 0.5rem 0 0 1.5rem; padding: 0;">
                        <li>Sử dụng tên tỉnh/thành phố đầy đủ (ví dụ: "Thành phố Hồ Chí Minh", "Thành phố Hà Nội")</li>
                        <li>Hoặc sử dụng autocomplete để chọn từ danh sách gợi ý</li>
                        <li>Kiểm tra chính tả và dấu tiếng Việt</li>
                    </ul>
                </div>
            </div>
        `;
        resultDiv.style.display = 'block';
    } else {
        showErrorModal(message);
    }
}

function showErrorModal(message, type = 'error') {
    const overlay = document.getElementById('error-modal-overlay');
    const messageDiv = document.getElementById('error-modal-message');
    if (!overlay || !messageDiv) return;

    const header = overlay.querySelector('.error-modal-header');
    const icon = header ? header.querySelector('.error-icon') : null;

    messageDiv.textContent = message;

    if (header && icon) {
        if (type === 'success') {
            header.classList.remove('error');
            header.classList.add('success');
            icon.textContent = '✓';
        } else {
            header.classList.remove('success');
            header.classList.add('error');
            icon.textContent = '⚠️';
        }
    }

    overlay.classList.add('show');
    document.body.style.overflow = 'hidden';
}

function closeErrorModal(event) {
    if (event && event.target.classList.contains('error-modal-overlay')) {
        const overlay = document.getElementById('error-modal-overlay');
        if (overlay) {
            overlay.classList.remove('show');
            document.body.style.overflow = '';
        }
    } else {
        const overlay = document.getElementById('error-modal-overlay');
        if (overlay) {
            overlay.classList.remove('show');
            document.body.style.overflow = '';
        }
    }
}

// =============================================================================
// 5. Payload Builder & State Sync
// =============================================================================
function buildStep4GenerationPayload() {
    const originInput = document.getElementById('origin-input');
    const destinationInput = document.getElementById('destination-input');
    const startDateInput = document.getElementById('start-date');
    const daysInput = document.getElementById('days');
    const travelersInput = document.getElementById('travelers');
    const travelStyleInput = document.getElementById('travel-style');

    const originName = workflowState.step1Data?.origin?.name || originInput?.value?.trim() || '';
    const destinationName = workflowState.step1Data?.destination?.name || destinationInput?.value?.trim() || '';
    const startDateIso = normalizeDateToIso(workflowState.step2Data?.start_date || startDateInput?.value || '');
    const durationDays = Math.min(14, Math.max(1, Number(workflowState.step2Data?.days || daysInput?.value || 1)));
    const groupSize = Math.min(20, Math.max(1, Number(workflowState.step2Data?.travelers || travelersInput?.value || 1)));
    const childrenRaw = Number(workflowState.step2Data?.children_count ?? document.getElementById('children-count')?.value ?? 0);
    const childrenCount = Math.min(Math.max(0, groupSize - 1), Math.max(0, Number.isFinite(childrenRaw) ? childrenRaw : 0));
    const preferredTransport = workflowState.step2Data?.preferred_transport || document.getElementById('preferred-transport')?.value || 'auto';
    const travelStyle = workflowState.step2Data?.travel_style || travelStyleInput?.value || 'standard';

    const originLat = getNumericDatasetValue(originInput, 'lat', Number(workflowState.step1Data?.origin?.latitude));
    const originLng = getNumericDatasetValue(originInput, 'lon', Number(workflowState.step1Data?.origin?.longitude));
    const destinationLat = getNumericDatasetValue(destinationInput, 'lat', Number(workflowState.step1Data?.destination?.latitude));
    const destinationLng = getNumericDatasetValue(destinationInput, 'lon', Number(workflowState.step1Data?.destination?.longitude));

    const customBudget = Number(document.getElementById('custom-budget-input')?.value || 0);
    const hydratedIntent = workflowState.landingIntent || {};
    const resolvedBudget = customBudget > 0 ? customBudget : (Number(hydratedIntent.budget) || null);

    const payload = {
        start_location: {
            name: originName,
            coordinates: [Number.isFinite(originLat) ? originLat : null, Number.isFinite(originLng) ? originLng : null]
        },
        destination_location: {
            name: destinationName,
            coordinates: [Number.isFinite(destinationLat) ? destinationLat : null, Number.isFinite(destinationLng) ? destinationLng : null]
        },
        start_date: startDateIso,
        duration_days: durationDays,
        group_size: groupSize,
        travel_style: travelStyle,
        origin: originName,
        destination: destinationName,
        waypoints: typeof getStep1Waypoints === 'function' ? getStep1Waypoints() : (workflowState.step1Data?.waypoints || []),
        days: durationDays,
        travelers: groupSize,
        children_count: childrenCount,
        preferred_transport: preferredTransport,
        rooms: 1,
        interests: Array.isArray(hydratedIntent.interests) ? hydratedIntent.interests : [],
        special_notes: hydratedIntent.special_notes || '',
        prompt_context: hydratedIntent.prompt || '',
        transport_preference: preferredTransport !== 'auto' ? preferredTransport : (hydratedIntent.transport || ''),
        preferred_transport: hydratedIntent.transport || workflowState.step2Data?.selected_transport?.method || '',
        telemetry_contract_version: 'v1'
    };

    if (resolvedBudget) {
        payload.budget = resolvedBudget;
        payload.budget_limit = resolvedBudget;
    }

    if (workflowState.step3Data?.selected_hotel) {
        payload.selected_hotel = workflowState.step3Data.selected_hotel;
    }

    return payload;
}

function hydrateWorkflowStateFromPayload(payload) {
    if (!payload) {
        return;
    }

    const originInput = document.getElementById('origin-input');
    const destinationInput = document.getElementById('destination-input');
    const startDateInput = document.getElementById('start-date');
    const daysInput = document.getElementById('days');
    const travelersInput = document.getElementById('travelers');
    const travelStyleInput = document.getElementById('travel-style');

    if (originInput && payload.origin) {
        originInput.value = payload.origin;
        const [lat, lon] = payload.start_location?.coordinates || [];
        if (Number.isFinite(lat)) originInput.dataset.lat = String(lat);
        if (Number.isFinite(lon)) originInput.dataset.lon = String(lon);
    }

    if (destinationInput && payload.destination) {
        destinationInput.value = payload.destination;
        const [lat, lon] = payload.destination_location?.coordinates || [];
        if (Number.isFinite(lat)) destinationInput.dataset.lat = String(lat);
        if (Number.isFinite(lon)) destinationInput.dataset.lon = String(lon);
    }

    if (startDateInput && payload.start_date) {
        startDateInput.value = formatIsoDateForDisplay(payload.start_date);
    }
    if (daysInput && payload.days) daysInput.value = payload.days;
    if (travelersInput && payload.travelers) travelersInput.value = payload.travelers;
    if (travelStyleInput && payload.travel_style) {
        travelStyleInput.value = payload.travel_style;
        travelStyleInput.dispatchEvent(new Event('change', { bubbles: true }));
    }

    workflowState.step1Data = {
        origin: {
            name: payload.origin,
            latitude: payload.start_location?.coordinates?.[0] ?? null,
            longitude: payload.start_location?.coordinates?.[1] ?? null
        },
        destination: {
            name: payload.destination,
            latitude: payload.destination_location?.coordinates?.[0] ?? null,
            longitude: payload.destination_location?.coordinates?.[1] ?? null
        }
    };

    workflowState.step2Data = {
        ...(workflowState.step2Data || {}),
        start_date: payload.start_date,
        days: payload.days,
        travelers: payload.travelers,
        travel_style: payload.travel_style || 'standard'
    };

    if (payload.selected_hotel) {
        workflowState.step3Data = {
            ...(workflowState.step3Data || {}),
            selected_hotel: payload.selected_hotel
        };
    }
}

// =============================================================================
// 6. Landing Intent Extraction & Hydration
// =============================================================================
function extractDestinationFromPrompt(prompt) {
    if (!prompt) return '';

    const knownDestinations = [
        'Tỉnh Đồng Nai',
        'Thành phố Biên Hòa',
        'Thành phố Long Khánh',
        'Đồng Nai',
        'Biên Hòa',
        'Long Khánh',
        'Đà Nẵng',
        'Hội An',
        'Hạ Long',
        'Sa Pa',
        'Huế',
        'Nha Trang',
        'Phú Quốc',
        'Hà Nội',
        'Thành phố Hồ Chí Minh',
        'TP Hồ Chí Minh'
    ];

    const directMatch = knownDestinations.find((destination) =>
        prompt.toLowerCase().includes(destination.toLowerCase())
    );
    if (directMatch) {
        return directMatch;
    }

    const regexPatterns = [
        /(?:ở|đến|tới|đi)\s+([^,.;\n]+)/i,
        /lịch trình cho\s+([^,.;\n]+)/i
    ];

    for (const pattern of regexPatterns) {
        const match = prompt.match(pattern);
        if (match && match[1]) {
            return match[1].trim();
        }
    }

    return '';
}

function renderLandingIntentBanner(intent) {
    const banner = document.getElementById('landing-intent-banner');
    const summaryEl = document.getElementById('intent-banner-summary');
    const notesEl = document.getElementById('intent-banner-notes');
    const askLink = document.getElementById('intent-ask-assistant');
    const dismissBtn = document.getElementById('intent-banner-dismiss');
    if (!banner || !summaryEl || !intent || !intent.prompt) return;

    const parts = [];
    if (intent.origin && intent.destination) {
        parts.push(`${intent.origin} → ${intent.destination}`);
    } else if (intent.destination) {
        parts.push(`Điểm đến: ${intent.destination}`);
    }
    if (intent.days) parts.push(`${intent.days} ngày`);
    if (intent.travelers) parts.push(`${intent.travelers} người`);
    if (intent.budget) {
        parts.push(`${new Intl.NumberFormat('vi-VN').format(intent.budget)} ₫`);
    }
    summaryEl.textContent = parts.length ? parts.join(' · ') : intent.prompt;

    if (notesEl) {
        if (intent.special_notes) {
            notesEl.textContent = `Lưu ý từ mô tả: ${intent.special_notes}`;
            notesEl.hidden = false;
        } else {
            notesEl.hidden = true;
        }
    }

    if (askLink) {
        const q = new URLSearchParams({ prompt: intent.prompt, auto_send: '1' });
        askLink.href = `/assistant?${q.toString()}`;
    }

    if (dismissBtn && !dismissBtn.dataset.bound) {
        dismissBtn.dataset.bound = '1';
        dismissBtn.addEventListener('click', () => {
            banner.hidden = true;
        });
    }

    banner.hidden = false;
}

async function validateHydratedStep1(origin, destination) {
    if (!origin || !destination || !document.querySelector('#logout-form')) return;
    try {
        const response = await fetch('/api/v1/travel-plans/step1/', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': getCookie('csrftoken')
            },
            body: JSON.stringify({ origin, destination })
        });
        if (!response.ok) return;
        const data = await response.json();
        if (data.status !== 'success') return;
        workflowState.step1Data = data;
        const originInput = document.getElementById('origin-input');
        const destinationInput = document.getElementById('destination-input');
        if (originInput && data.origin) {
            if (data.origin.latitude != null) originInput.dataset.lat = data.origin.latitude;
            if (data.origin.longitude != null) originInput.dataset.lon = data.origin.longitude;
        }
        if (destinationInput && data.destination) {
            if (data.destination.latitude != null) destinationInput.dataset.lat = data.destination.latitude;
            if (data.destination.longitude != null) destinationInput.dataset.lon = data.destination.longitude;
        }
        if (typeof displayStep1Result === 'function') {
            displayStep1Result(data);
        }
    } catch {
        // Ignore silent pre-validation network errors on initial hydration
    }
}

function hydrateLandingIntent() {
    const originInput = document.getElementById('origin-input');
    const destinationInput = document.getElementById('destination-input');
    if (!originInput && !destinationInput) {
        return;
    }

    const params = new URLSearchParams(window.location.search);
    let stored = {};

    try {
        const rawStored = sessionStorage.getItem(LANDING_INTENT_KEY);
        if (rawStored) {
            stored = JSON.parse(rawStored) || {};
            sessionStorage.removeItem(LANDING_INTENT_KEY);
        }
    } catch (error) {
        console.warn('Không thể đọc intent từ landing page:', error);
    }

    const prompt = params.get('prompt') || stored.prompt || '';
    const parsedFromPrompt = (prompt && typeof window.parseTravelPrompt === 'function')
        ? window.parseTravelPrompt(prompt)
        : {};

    const intent = {
        ...parsedFromPrompt,
        ...stored,
        prompt: prompt || stored.prompt || '',
        origin: params.get('origin') || stored.origin || parsedFromPrompt.origin || '',
        destination: params.get('destination') || stored.destination || parsedFromPrompt.destination || extractDestinationFromPrompt(prompt),
        days: stored.days ?? parsedFromPrompt.days ?? null,
        travelers: stored.travelers ?? parsedFromPrompt.travelers ?? null,
        budget: stored.budget ?? parsedFromPrompt.budget ?? null,
        transport: stored.transport || parsedFromPrompt.transport || '',
        pace: stored.pace || parsedFromPrompt.pace || '',
        styles: (Array.isArray(stored.styles) && stored.styles.length) ? stored.styles : (parsedFromPrompt.styles || []),
        interests: (Array.isArray(stored.interests) && stored.interests.length) ? stored.interests : (parsedFromPrompt.interests || []),
        special_notes: stored.special_notes || parsedFromPrompt.special_notes || ''
    };

    workflowState.landingIntent = intent;

    if (originInput && intent.origin && !originInput.value.trim()) {
        originInput.value = intent.origin;
        originInput.dataset.prefilledSource = 'landing';
        originInput.dispatchEvent(new Event('input', { bubbles: true }));
    }

    if (destinationInput && intent.destination && !destinationInput.value.trim()) {
        destinationInput.value = intent.destination;
        destinationInput.dataset.prefilledSource = 'landing';
        destinationInput.dispatchEvent(new Event('input', { bubbles: true }));
    }

    const daysInput = document.getElementById('days');
    if (daysInput && intent.days) {
        daysInput.value = String(Math.min(14, Math.max(1, Number(intent.days))));
        daysInput.dispatchEvent(new Event('input', { bubbles: true }));
        daysInput.dispatchEvent(new Event('change', { bubbles: true }));
    }

    const travelersInput = document.getElementById('travelers');
    if (travelersInput && intent.travelers) {
        travelersInput.value = String(Math.min(20, Math.max(1, Number(intent.travelers))));
        travelersInput.dispatchEvent(new Event('input', { bubbles: true }));
        travelersInput.dispatchEvent(new Event('change', { bubbles: true }));
    }

    const childrenInput = document.getElementById('children-count');
    if (childrenInput && (intent.children_count || /trẻ em|bé|em bé|nhỏ/i.test(intent.special_notes || intent.prompt || ''))) {
        const childVal = Number(intent.children_count || 1);
        childrenInput.value = String(Math.min(15, Math.max(0, childVal)));
        childrenInput.dispatchEvent(new Event('input', { bubbles: true }));
        childrenInput.dispatchEvent(new Event('change', { bubbles: true }));
    }

    const transportSelect = document.getElementById('preferred-transport');
    if (transportSelect && intent.transport) {
        const t = String(intent.transport).toLowerCase();
        if (t.includes('ô tô') || t.includes('personal_car') || t.includes('xe hơi') || t.includes('xe riêng')) {
            transportSelect.value = 'personal_car';
        } else if (t.includes('máy bay') || t.includes('flight')) {
            transportSelect.value = 'flight';
        } else if (t.includes('tàu') || t.includes('train')) {
            transportSelect.value = 'train';
        } else if (t.includes('xe khách') || t.includes('bus')) {
            transportSelect.value = 'bus';
        }
        transportSelect.dispatchEvent(new Event('change', { bubbles: true }));
    }

    const customBudgetInput = document.getElementById('custom-budget-input');
    if (customBudgetInput && intent.budget) {
        customBudgetInput.value = String(intent.budget);
        document.querySelectorAll('.step3-budget-preset').forEach((btn) => {
            btn.classList.toggle('is-selected', Number(btn.dataset.budgetVnd) === Number(intent.budget));
        });
        customBudgetInput.dispatchEvent(new Event('input', { bubbles: true }));
    }

    if (intent.pace) {
        document.querySelectorAll('.step2-pace-pill').forEach((pill) => {
            pill.classList.toggle('is-selected', pill.dataset.pace === intent.pace);
        });
    }

    const travelStyleSelect = document.getElementById('travel-style');
    if (travelStyleSelect && Array.isArray(intent.styles) && intent.styles.length) {
        const applyStyleMatch = () => {
            const options = Array.from(travelStyleSelect.options);
            const match = intent.styles
                .map((candidate) => options.find((opt) => opt.value === candidate))
                .find(Boolean);
            if (match) {
                travelStyleSelect.value = match.value;
                travelStyleSelect.dispatchEvent(new Event('change', { bubbles: true }));
            }
        };
        travelStyleSelect.addEventListener('travel-styles:loaded', applyStyleMatch, { once: true });
        applyStyleMatch();
    }

    if (intent.prompt) {
        renderLandingIntentBanner(intent);
    }

    if (intent.origin && intent.destination) {
        validateHydratedStep1(intent.origin, intent.destination);
    }
}

// =============================================================================
// 7. Namespace & Global Exports
// =============================================================================
Object.assign(window.ViVuPlanner, {
    state: workflowState,
    constants: {
        LANDING_INTENT_KEY,
        ACTIVE_TRAVEL_STREAM_STORAGE_KEY,
        AUTH_REQUIRED_MESSAGE,
        ACCESS_DENIED_MESSAGE,
        STREAM_FAILURE_MESSAGE,
        LOGIN_PATH
    },
    escapeHtml,
    formatCurrency,
    getCookie,
    normalizeDateToIso,
    formatIsoDateForDisplay,
    getNumericDatasetValue,
    parseJsonResponse,
    buildProtectedApiError,
    redirectToIdentityPortal,
    guardProtectedResponse,
    isProtectedFlowError,
    showError,
    showErrorModal,
    closeErrorModal,
    buildStep4GenerationPayload,
    hydrateWorkflowStateFromPayload,
    extractDestinationFromPrompt,
    renderLandingIntentBanner,
    validateHydratedStep1,
    hydrateLandingIntent
});

window.showError = showError;
window.showErrorModal = showErrorModal;
window.closeErrorModal = closeErrorModal;
