/**
 * Vi Vu Planner — Step 4 SSE Streaming, Thread Persistence & Reload Recovery
 */
window.ViVuPlanner = window.ViVuPlanner || {};

// =============================================================================
// 1. Thread ID & Stream Persistence Helpers
// =============================================================================
function generateTravelPlanThreadId() {
    const randomPart = Math.random().toString(16).slice(2, 10);
    return `travel-plan-${Date.now()}-${randomPart}`;
}

function persistActiveTravelStream(payload) {
    try {
        window.localStorage.setItem(ACTIVE_TRAVEL_STREAM_STORAGE_KEY, JSON.stringify(payload));
    } catch (error) {
        console.warn('Không thể lưu thread_id tạm thời của luồng AI.', error);
    }
}

function loadPersistedTravelStream() {
    try {
        const raw = window.localStorage.getItem(ACTIVE_TRAVEL_STREAM_STORAGE_KEY);
        return raw ? JSON.parse(raw) : null;
    } catch (error) {
        console.warn('Không thể đọc thread_id đã lưu cho luồng AI.', error);
        return null;
    }
}

function clearPersistedTravelStream() {
    try {
        window.localStorage.removeItem(ACTIVE_TRAVEL_STREAM_STORAGE_KEY);
    } catch (error) {
        console.warn('Không thể xóa thread_id tạm thời của luồng AI.', error);
    }
}

function resetStreamTrackingState() {
    workflowState.streamedDayKeys = new Set();
    workflowState.streamedProgressKeys = new Set();
}

// =============================================================================
// 2. Streaming Skeleton & Day Card UI
// =============================================================================
function renderStreamingSkeletonDays(totalDays) {
    return Array.from({ length: totalDays }, (_, index) => `
        <article id="stream-day-skeleton-${index + 1}" class="timeline-day transition-all duration-300 ease-out opacity-80">
            <div class="timeline-day-header">
                <div>
                    <h4 class="text-base font-bold text-foreground">Ngày ${index + 1}</h4>
                    <div class="timeline-day-meta">
                        <span class="timeline-chip">Đang chờ AI hoàn thiện</span>
                    </div>
                </div>
                <span class="day-toggle-icon theme-text-muted">
                    ${renderWorkflowIcon('hourglass')}
                </span>
            </div>
            <div class="timeline-day-body" style="display:block;">
                <div class="timeline-sections">
                    <div class="loading-line lg"></div>
                    <div class="loading-line md" style="margin-top:0.85rem;"></div>
                </div>
            </div>
        </article>
    `).join('');
}

function renderStep4StreamingShell(payload, threadId) {
    const totalDays = Math.max(1, Number(payload?.days || payload?.duration_days || 1));
    const routeText = `${payload.origin || 'Điểm đi'} → ${payload.destination || 'Điểm đến'}`;

    return `
        <div class="step4-shell">
            ${renderStepPanel({
                icon: 'fa-solid fa-tower-broadcast',
                title: 'Vi Vu đang phát lịch trình theo thời gian thực',
                subtitle: 'Luồng AI sẽ tự khôi phục nếu bạn tải lại trang trong lúc hệ thống còn giữ thread.',
                content: `
                    <div class="plan-overview-grid transition-all duration-300 ease-out">
                        <article class="plan-overview-card">
                            <span class="summary-label">Thread</span>
                            <span class="summary-value">${escapeHtml(threadId)}</span>
                        </article>
                        <article class="plan-overview-card">
                            <span class="summary-label">Tuyến hành trình</span>
                            <span class="summary-value">${escapeHtml(routeText)}</span>
                        </article>
                        <article class="plan-overview-card">
                            <span class="summary-label">Trạng thái</span>
                            <span id="step4-stream-status" class="summary-value">Đang khởi tạo luồng AI...</span>
                        </article>
                    </div>
                    <div id="step4-stream-progress" class="timeline-list mt-5 transition-all duration-300 ease-out">
                        <div class="itinerary-activity">Đang chuẩn bị kết nối tới máy chủ phát trực tuyến...</div>
                    </div>
                `
            })}
            ${renderStepPanel({
                icon: 'fa-solid fa-calendar-days',
                title: 'Ngày đã hoàn thiện',
                subtitle: 'Mỗi thẻ sẽ thay thế skeleton ngay khi backend phát sự kiện day_ready.',
                content: `<div id="step4-stream-days" class="timeline-shell transition-all duration-300 ease-out">${renderStreamingSkeletonDays(totalDays)}</div>`
            })}
        </div>
    `;
}

function renderStreamingTimelineItem(item) {
    if (!item || typeof item !== 'object') {
        return '';
    }

    const time = escapeHtml(item.time || item.time_slot || '');
    const activityName = escapeHtml(item.activity_name || item.activity || 'Hoạt động');
    const note = escapeHtml(item.note || item.description || '');
    const placeName = escapeHtml(item.place_name || '');

    return `
        <article class="itinerary-activity transition-all duration-300 ease-out">
            ${time ? `<div class="timeline-chip">${time}</div>` : ''}
            <div class="mt-2 text-sm font-semibold text-foreground">${activityName}</div>
            ${placeName ? `<div class="budget-inline-meta">Địa điểm: ${placeName}</div>` : ''}
            ${note ? `<div class="budget-inline-meta">${note}</div>` : ''}
        </article>
    `;
}

function upsertStreamingDayCard(dayPayload) {
    const container = document.getElementById('step4-stream-days');
    if (!container || !dayPayload) {
        return;
    }

    const dayNumber = Number(dayPayload.day || 0) || 1;
    const dayKey = `day:${dayNumber}`;
    const cardId = `stream-day-card-${dayNumber}`;
    const skeleton = document.getElementById(`stream-day-skeleton-${dayNumber}`);
    const existing = document.getElementById(cardId);
    const timeline = Array.isArray(dayPayload.timeline) ? dayPayload.timeline : [];

    const markup = `
        <article id="${cardId}" class="timeline-day transition-all duration-300 ease-out">
            <div class="timeline-day-header">
                <div>
                    <h4 class="text-base font-bold text-foreground">Ngày ${dayNumber}${dayPayload.date ? ` (${escapeHtml(dayPayload.date)})` : ''}${dayPayload.theme ? `: ${escapeHtml(dayPayload.theme)}` : ''}</h4>
                    <div class="timeline-day-meta">
                        <span class="timeline-chip">${renderWorkflowIcon('clock')} ${timeline.length} mốc hoạt động</span>
                        <span class="timeline-chip">${renderWorkflowIcon('check')} Đã sẵn sàng</span>
                    </div>
                </div>
            </div>
            <div class="timeline-day-body" style="display:block;">
                <div class="timeline-sections">
                    <section class="timeline-section">
                        <div class="timeline-section-title">
                            ${renderWorkflowIcon('map')}
                            <span>Lộ trình trong ngày</span>
                        </div>
                        <div class="timeline-list">
                            ${timeline.length ? timeline.map(renderStreamingTimelineItem).join('') : renderEmptyState('AI chưa gửi chi tiết timeline cho ngày này.')}
                        </div>
                    </section>
                </div>
            </div>
        </article>
    `;

    workflowState.streamedDayKeys.add(dayKey);

    if (existing) {
        existing.outerHTML = markup;
    } else if (skeleton) {
        skeleton.outerHTML = markup;
    } else {
        container.insertAdjacentHTML('beforeend', markup);
    }
}

function appendStreamingProgress(step, message) {
    const progressContainer = document.getElementById('step4-stream-progress');
    const statusNode = document.getElementById('step4-stream-status');

    if (statusNode && message) {
        statusNode.textContent = message;
    }
    if (!progressContainer || !message) {
        return;
    }

    const progressKey = `${step || 'general'}:${message}`;
    if (workflowState.streamedProgressKeys.has(progressKey)) {
        return;
    }

    workflowState.streamedProgressKeys.add(progressKey);
    progressContainer.insertAdjacentHTML('beforeend', `
        <div class="itinerary-activity transition-all duration-300 ease-out">
            <strong class="block text-sm text-foreground">${escapeHtml(step || 'planning')}</strong>
            <span class="budget-inline-meta">${escapeHtml(message)}</span>
        </div>
    `);
}

// =============================================================================
// 3. SSE Lifecycle & Reconnect Handling
// =============================================================================
function cleanupActiveStream({ clearStorage = true, clearData = false } = {}) {
    if (workflowState.activeStream?.eventSource) {
        workflowState.activeStream.eventSource.close();
    }

    if (workflowState.postStreamReconnectTimer) {
        window.clearTimeout(workflowState.postStreamReconnectTimer);
        workflowState.postStreamReconnectTimer = null;
    }

    workflowState.activeStream = null;
    resetStreamTrackingState();

    if (clearStorage) {
        clearPersistedTravelStream();
    }

    if (clearData) {
        workflowState.step4Data = null;
    }
}

function handleStreamEvent(eventType, payload) {
    if (!payload || typeof payload !== 'object') {
        return;
    }

    if (eventType === 'connected') {
        appendStreamingProgress('connected', payload.message || 'Đã kết nối tới luồng SSE.');
        return;
    }

    if (eventType === 'progress') {
        appendStreamingProgress(payload.step, payload.message || 'Đang xử lý lịch trình.');
        return;
    }

    if (eventType === 'day_ready') {
        upsertStreamingDayCard(payload);
        appendStreamingProgress('day_ready', `Đã hoàn thiện ngày ${payload.day}.`);
        return;
    }

    if (eventType === 'completed') {
        if (workflowState.activeStream) {
            workflowState.activeStream.status = 'completed';
        }

        const completedData = payload.response || payload;
        workflowState.step4Data = completedData?.plan ? completedData : buildSafeFallbackStep4Data(
            buildStep4GenerationPayload(),
            'Vi Vu đã kết thúc luồng nhưng chưa trả về cấu trúc JSON đầy đủ.'
        );

        displayStep4Result(workflowState.step4Data);
        cleanupActiveStream({ clearStorage: true, clearData: false });

        const createBtn = document.getElementById('step4-create');
        if (createBtn) {
            createBtn.disabled = false;
            createBtn.setAttribute('aria-disabled', 'false');
            createBtn.innerHTML = `${renderWorkflowIcon('sparkles')} Tạo lại lịch trình`;
        }

        showErrorModal('Lịch trình đã được tạo thành công.', 'success');
        return;
    }

    if (eventType === 'error') {
        appendStreamingProgress('error', payload.message || STREAM_FAILURE_MESSAGE);
        cleanupActiveStream({ clearStorage: false, clearData: false });
        showErrorModal(payload.message || STREAM_FAILURE_MESSAGE);

        const createBtn = document.getElementById('step4-create');
        if (createBtn) {
            createBtn.disabled = false;
            createBtn.setAttribute('aria-disabled', 'false');
            createBtn.innerHTML = `${renderWorkflowIcon('sparkles')} Tạo lịch trình`;
        }
    }
}

function registerActiveStream(threadId, payload, mode = 'live') {
    workflowState.activeStream = {
        threadId,
        payload,
        mode,
        eventSource: null,
        status: 'running'
    };
    resetStreamTrackingState();
    persistActiveTravelStream({
        threadId,
        payload,
        mode,
        savedAt: new Date().toISOString()
    });
}

function connectTravelPlanEventSource(threadId) {
    const streamUrl = `/api/v1/travel-plans/stream/${encodeURIComponent(threadId)}/`;
    const eventSource = new EventSource(streamUrl);

    if (!workflowState.activeStream) {
        workflowState.activeStream = { threadId, eventSource, status: 'running' };
    } else {
        workflowState.activeStream.eventSource = eventSource;
        workflowState.activeStream.status = 'running';
    }

    ['connected', 'progress', 'day_ready', 'completed', 'error'].forEach((eventName) => {
        eventSource.addEventListener(eventName, (event) => {
            if (eventName === 'error' && !event.data) {
                return;
            }
            let payload = {};
            try {
                payload = event.data ? JSON.parse(event.data) : {};
            } catch (error) {
                console.error('Không thể parse SSE payload:', error, event.data);
            }
            handleStreamEvent(eventName, payload);
        });
    });

    eventSource.onerror = () => {
        if (!workflowState.activeStream || workflowState.activeStream.threadId !== threadId) {
            eventSource.close();
            return;
        }

        eventSource.close();
        workflowState.activeStream.eventSource = null;

        if (workflowState.activeStream.status === 'completed') {
            return;
        }

        appendStreamingProgress('reconnect', 'Luồng SSE bị gián đoạn, đang thử kết nối lại...');
        workflowState.postStreamReconnectTimer = window.setTimeout(() => {
            connectTravelPlanEventSource(threadId);
        }, 1200);
    };
}

async function bootstrapTravelPlanStream(payload, threadId) {
    const response = await fetch('/api/v1/travel-plans/', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': getCookie('csrftoken')
        },
        body: JSON.stringify({
            ...payload,
            thread_id: threadId
        })
    });

    await guardProtectedResponse(response);

    if (!response.ok) {
        let errorPayload = {};
        try {
            errorPayload = await parseJsonResponse(response, 'Không thể khởi tạo luồng AI.');
        } catch (error) {
            throw new Error(error.message || 'Không thể khởi tạo luồng AI.');
        }
        throw new Error(errorPayload.error || 'Không thể khởi tạo luồng AI.');
    }

    if (response.body?.cancel) {
        try {
            await response.body.cancel();
        } catch (error) {
            console.warn('Không thể đóng bootstrap stream phụ.', error);
        }
    }

    connectTravelPlanEventSource(threadId);
}

async function preflightTravelPlanStream(threadId) {
    const response = await fetch(`/api/v1/travel-plans/stream/${encodeURIComponent(threadId)}/`, {
        method: 'GET',
        headers: {
            Accept: 'text/event-stream'
        }
    });

    await guardProtectedResponse(response);

    if (!response.ok) {
        let errorPayload = {};
        try {
            errorPayload = await parseJsonResponse(response, 'Không thể khôi phục luồng AI.');
        } catch (error) {
            throw new Error(error.message || 'Không thể khôi phục luồng AI.');
        }
        throw new Error(errorPayload.error || 'Không thể khôi phục luồng AI.');
    }

    if (response.body?.cancel) {
        try {
            await response.body.cancel();
        } catch (error) {
            console.warn('Không thể đóng preflight stream phụ.', error);
        }
    }
}

// =============================================================================
// 4. Live Step 4 Trigger & Reload Recovery
// =============================================================================
async function createFinalPlan() {
    const createBtn = document.getElementById('step4-create');
    const resultDiv = document.getElementById('step4-result');
    const payload = buildStep4GenerationPayload();

    if (!payload.origin || !payload.destination || !payload.start_date) {
        showErrorModal('Thiếu dữ liệu hành trình. Vui lòng kiểm tra lại 4 bước trước khi tạo lịch trình.');
        return;
    }

    if (workflowState.activeStream?.threadId) {
        showErrorModal('Luồng AI hiện tại vẫn đang chạy. Vui lòng chờ hoàn tất hoặc tải lại trang để khôi phục.');
        return;
    }

    const threadId = generateTravelPlanThreadId();
    const originalLabel = createBtn ? createBtn.innerHTML : '';

    if (createBtn) {
        createBtn.disabled = true;
        createBtn.setAttribute('aria-disabled', 'true');
        createBtn.innerHTML = '<span class="loading-spinner"></span> Đang khởi tạo luồng AI...';
    }
    const saveBtn = document.getElementById('step4-save');
    if (saveBtn) {
        saveBtn.disabled = true;
        saveBtn.setAttribute('aria-disabled', 'true');
    }

    if (resultDiv) {
        resultDiv.innerHTML = renderStep4StreamingShell(payload, threadId);
    }

    try {
        workflowState.step4Data = { status: 'streaming' };
        registerActiveStream(threadId, payload, 'live');
        appendStreamingProgress('bootstrap', 'Đã tạo thread_id, đang yêu cầu backend bắt đầu lập lịch trình...');
        await bootstrapTravelPlanStream(payload, threadId);
    } catch (error) {
        console.error('Create final plan stream error:', error);
        cleanupActiveStream({ clearStorage: true, clearData: false });

        if (isProtectedFlowError(error)) {
            if (resultDiv) {
                resultDiv.innerHTML = renderEmptyState('Vui lòng đăng nhập để khởi chạy luồng AI và lưu lịch trình.');
            }
            if (createBtn) {
                createBtn.disabled = false;
                createBtn.setAttribute('aria-disabled', 'false');
                createBtn.innerHTML = originalLabel || `${renderWorkflowIcon('sparkles')} Tạo lịch trình`;
            }
            return;
        }

        if (!workflowState.step4Data?.plan) {
            workflowState.step4Data = buildSafeFallbackStep4Data(
                payload,
                error.message || 'Không thể hoàn thiện lịch trình AI.'
            );
        }
        displayStep4Result(workflowState.step4Data);
        showErrorModal(error.message || 'Không thể hoàn tất lịch trình lúc này. Vui lòng thử lại.');
        if (createBtn) {
            createBtn.disabled = false;
            createBtn.innerHTML = originalLabel || `${renderWorkflowIcon('sparkles')} Tạo lịch trình`;
        }
    }
}

async function resumeTravelPlanStreamFromStorage() {
    const persisted = loadPersistedTravelStream();
    if (!persisted?.threadId || !persisted?.payload) {
        return;
    }

    hydrateWorkflowStateFromPayload(persisted.payload);
    workflowState.step4Data = workflowState.step4Data || { status: 'streaming' };
    goToStep(4);

    const resultDiv = document.getElementById('step4-result');
    const createBtn = document.getElementById('step4-create');
    if (resultDiv) {
        resultDiv.innerHTML = renderStep4StreamingShell(persisted.payload, persisted.threadId);
    }
    if (createBtn) {
        createBtn.disabled = true;
        createBtn.innerHTML = '<span class="loading-spinner"></span> Đang khôi phục luồng AI...';
    }

    registerActiveStream(persisted.threadId, persisted.payload, 'resume');
    appendStreamingProgress('resume', 'Đã tìm thấy thread_id trước đó, đang phát lại tiến độ...');

    try {
        await preflightTravelPlanStream(persisted.threadId);
    } catch (error) {
        cleanupActiveStream({ clearStorage: true, clearData: true });
        if (!isProtectedFlowError(error)) {
            showErrorModal(error.message || 'Không thể khôi phục luồng AI.');
        }
        if (createBtn) {
            createBtn.disabled = false;
            createBtn.setAttribute('aria-disabled', 'false');
            createBtn.innerHTML = `${renderWorkflowIcon('sparkles')} Tạo lịch trình`;
        }
        return;
    }

    connectTravelPlanEventSource(persisted.threadId);
}

// =============================================================================
// 5. Namespace & Global Exports
// =============================================================================
Object.assign(window.ViVuPlanner, {
    generateTravelPlanThreadId,
    persistActiveTravelStream,
    loadPersistedTravelStream,
    clearPersistedTravelStream,
    resetStreamTrackingState,
    renderStreamingSkeletonDays,
    renderStep4StreamingShell,
    renderStreamingTimelineItem,
    upsertStreamingDayCard,
    appendStreamingProgress,
    cleanupActiveStream,
    handleStreamEvent,
    registerActiveStream,
    connectTravelPlanEventSource,
    bootstrapTravelPlanStream,
    preflightTravelPlanStream,
    createFinalPlan,
    resumeTravelPlanStreamFromStorage
});

window.createFinalPlan = createFinalPlan;
