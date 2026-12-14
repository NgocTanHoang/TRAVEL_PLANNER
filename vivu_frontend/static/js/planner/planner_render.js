/**
 * Vi Vu Planner — Step 1-4 Result Renderers, Icons, Safe Fallback & Save Helper
 */
window.ViVuPlanner = window.ViVuPlanner || {};

// =============================================================================
// 1. Shared UI & Icon Helpers
// =============================================================================
function renderEmptyState(message) {
    return `<div class="empty-state-card">${escapeHtml(message)}</div>`;
}

function renderWorkflowIcon(iconKey) {
    const key = String(iconKey || '');
    if (key.includes('chevron-up')) {
        return '<svg class="h-4 w-4" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m18 15-6-6-6 6"/></svg>';
    }
    if (key.includes('chevron-down')) {
        return '<svg class="h-4 w-4" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m6 9 6 6 6-6"/></svg>';
    }
    if (key.includes('wallet')) {
        return '<svg class="h-4 w-4" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M19 7V4a1 1 0 0 0-1-1H5a2 2 0 0 0 0 4h15a1 1 0 0 1 1 1v4h-3a2 2 0 0 0 0 4h3a1 1 0 0 0 1-1v-2a1 1 0 0 0-1-1"/><path d="M3 5v14a2 2 0 0 0 2 2h15a1 1 0 0 0 1-1v-4"/></svg>';
    }
    if (key.includes('hotel')) {
        return '<svg class="h-4 w-4" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10 22v-6.57"/><path d="M12 11h.01"/><path d="M12 7h.01"/><path d="M14 15.43V22"/><path d="M15 16a5 5 0 0 0-6 0"/><path d="M16 11h.01"/><path d="M16 7h.01"/><path d="M8 11h.01"/><path d="M8 7h.01"/><rect x="4" y="2" width="16" height="20" rx="2"/></svg>';
    }
    if (key.includes('calendar')) {
        return '<svg class="h-4 w-4" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="18" x="3" y="4" rx="2"/><path d="M16 2v4"/><path d="M8 2v4"/><path d="M3 10h18"/></svg>';
    }
    if (key.includes('clock') || key.includes('hourglass')) {
        return '<svg class="h-4 w-4" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>';
    }
    if (key.includes('check')) {
        return '<svg class="h-4 w-4" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>';
    }
    if (key.includes('utensils')) {
        return '<svg class="h-4 w-4" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 2v7c0 1.1.9 2 2 2h4a2 2 0 0 0 2-2V2"/><path d="M7 2v20"/><path d="M21 15V2v0a5 5 0 0 0-5 5v6c0 1.1.9 2 2 2h3Zm0 0v7"/></svg>';
    }
    if (key.includes('lightbulb')) {
        return '<svg class="h-4 w-4" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5"/><path d="M9 18h6"/><path d="M10 22h4"/></svg>';
    }
    if (key.includes('sparkles')) {
        return '<svg class="h-4 w-4" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9.937 15.5A2 2 0 0 0 8.5 14.063l-6.135-1.582a.5.5 0 0 1 0-.962L8.5 9.936A2 2 0 0 0 9.937 8.5l1.582-6.135a.5.5 0 0 1 .963 0L14.063 8.5A2 2 0 0 0 15.5 9.937l6.135 1.581a.5.5 0 0 1 0 .964L15.5 14.063a2 2 0 0 0-1.437 1.437l-1.582 6.135a.5.5 0 0 1-.963 0z"/></svg>';
    }
    return '<svg class="h-4 w-4" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="3"/></svg>';
}

function renderStepPanel({ icon, title, subtitle, content }) {
    return `
        <section class="step-panel">
            <div class="step-panel-header">
                <span class="step-panel-icon">${renderWorkflowIcon(icon)}</span>
                <div>
                    <h3 class="step-panel-title">${escapeHtml(title)}</h3>
                    <p class="step-panel-subtitle">${escapeHtml(subtitle)}</p>
                </div>
            </div>
            ${content}
        </section>
    `;
}

function renderStep4LoadingState(title = 'Vi Vu đang dựng blueprint', subtitle = 'Lịch trình tổng quan đang được ghép từ hoạt động, chi phí và gợi ý di chuyển.') {
    return `
        <div class="step4-shell animate-pulse">
            ${renderStepPanel({
                icon: 'fa-solid fa-road',
                title,
                subtitle,
                content: '<div class="loading-line lg"></div><div class="loading-line md" style="margin-top:0.85rem;"></div><div class="loading-line sm" style="margin-top:0.85rem;"></div>'
            })}
        </div>
    `;
}

// =============================================================================
// 2. Step 1–4 Result Renderers
// =============================================================================
function formatEstimatedDurationVi(raw) {
    const text = String(raw || '').trim();
    if (!text) return 'Đang cập nhật';
    const hm = /(\d+(?:\.\d+)?)\s*(?:h|giờ)\s*(\d+(?:\.\d+)?)?\s*(?:m|phút)?/i.exec(text);
    if (hm) {
        const hrs = Math.round(Number(hm[1] || 0));
        const mins = hm[2] !== undefined ? Math.round(Number(hm[2] || 0)) : 0;
        if (hrs > 0 && mins > 0) return `${hrs} giờ ${mins} phút`;
        if (hrs > 0) return `${hrs} giờ`;
        return `${mins} phút`;
    }
    const mOnly = /(\d+(?:\.\d+)?)\s*(?:m|phút)/i.exec(text);
    if (mOnly) {
        const total = Math.round(Number(mOnly[1] || 0));
        const hrs = Math.floor(total / 60);
        const mins = total % 60;
        if (hrs > 0 && mins > 0) return `${hrs} giờ ${mins} phút`;
        if (hrs > 0) return `${hrs} giờ`;
        return `${mins} phút`;
    }
    return text;
}

function displayStep1Result(data) {
    const resultDiv = document.getElementById('step1-result');
    if (!resultDiv) return;

    const distRounded = Number.isFinite(Number(data.distance_km))
        ? Math.round(Number(data.distance_km) * 10) / 10
        : data.distance_km;
    const durationText = formatEstimatedDurationVi(data.estimated_duration);

    resultDiv.innerHTML = `
        <div class="info-card">
            <h4>✅ Thông tin địa điểm</h4>
            <p><strong>Điểm đi:</strong> ${data.origin.name}</p>
            <p><strong>Điểm đến:</strong> ${data.destination.name}</p>
            <p><strong>Khoảng cách:</strong> ${distRounded} km</p>
            <p><strong>Thời gian di chuyển:</strong> ${escapeHtml(durationText)}</p>
            <p><strong>Phương tiện đề xuất:</strong> ${data.transport_icon} ${data.recommended_transport}</p>
        </div>
    `;
    resultDiv.style.display = 'block';
}

function displayStep2Result(data) {
    const resultDiv = document.getElementById('step2-result');
    if (!resultDiv) return;

    const transport = data.transport || {};
    const options = transport.options || [];

    let optionsHTML = '';
    if (options.length > 0) {
        optionsHTML = '<div class="transport-options">';
        options.forEach(opt => {
            optionsHTML += `
                <div class="transport-option">
                    <div class="transport-option-icon">${opt.icon}</div>
                    <div><strong>${opt.name}</strong></div>
                    <div style="font-size: 0.9rem; color: var(--color-gray-600);">
                        ${opt.estimated_time} - ${formatCurrency(opt.estimated_cost_vnd)} VNĐ
                    </div>
                </div>
            `;
        });
        optionsHTML += '</div>';
    }

    resultDiv.innerHTML = `
        <div class="info-card">
            <h4>✈️ Thông tin vận chuyển</h4>
            <p><strong>Khoảng cách:</strong> ${transport.distance_km || 0} km</p>
            <p><strong>Thời gian:</strong> ${(transport.duration_minutes / 60).toFixed(1)}h</p>
            <p><strong>Phương tiện đề xuất:</strong> ${data.recommended_transport}</p>
            ${optionsHTML}
        </div>
        <div class="info-card">
            <h4>📅 Thời gian</h4>
            <p><strong>Số ngày đề xuất:</strong> ${data.recommended_days || workflowState.step2Data.days} ngày</p>
        </div>
    `;
    resultDiv.style.display = 'block';
}

function displayStep3Result(data) {
    const resultDiv = document.getElementById('step3-result');
    if (!resultDiv) return;

    const budget = data.budget || {};
    const breakdown = budget.breakdown || {};
    const hotels = data.hotels || [];

    let budgetHTML = renderEmptyState('Chưa có dữ liệu ngân sách chi tiết cho hành trình này.');
    if (budget.total_vnd) {
        budgetHTML = `
            <div class="budget-grid">
                <article class="budget-stat-card">
                    <span class="budget-stat-label">Di chuyển</span>
                    <span class="budget-stat-value">${formatCurrency(breakdown.transport || 0)} VNĐ</span>
                </article>
                <article class="budget-stat-card">
                    <span class="budget-stat-label">Lưu trú</span>
                    <span class="budget-stat-value">${formatCurrency(breakdown.accommodation || 0)} VNĐ</span>
                </article>
                <article class="budget-stat-card">
                    <span class="budget-stat-label">Ăn uống</span>
                    <span class="budget-stat-value">${formatCurrency(breakdown.dining || 0)} VNĐ</span>
                </article>
                <article class="budget-stat-card">
                    <span class="budget-stat-label">Hoạt động</span>
                    <span class="budget-stat-value">${formatCurrency(breakdown.activities || 0)} VNĐ</span>
                </article>
                <article class="budget-stat-card">
                    <span class="budget-stat-label">Bình quân / người</span>
                    <span class="budget-stat-value">${formatCurrency(budget.per_person || 0)} VNĐ</span>
                </article>
                <article class="budget-stat-card is-highlight">
                    <span class="budget-stat-label">Tổng ngân sách</span>
                    <span class="budget-stat-value">${formatCurrency(budget.total_vnd)} VNĐ</span>
                    <span class="budget-inline-meta">Khoảng ${formatCurrency(budget.per_day || 0)} VNĐ / ngày cho toàn bộ lịch trình.</span>
                </article>
            </div>
        `;
    }

    let hotelsHTML = renderEmptyState('Chưa có khách sạn phù hợp được trả về ở bước này.');
    if (hotels.length > 0) {
        hotelsHTML = `
            <div class="hotels-grid">
                ${hotels.map((hotel, index) => {
                    let imageUrl = '';
                    if (hotel.images && hotel.images.length > 0) imageUrl = hotel.images[0];
                    else if (hotel.image_url) imageUrl = hotel.image_url;
                    else if (hotel.thumbnail) imageUrl = hotel.thumbnail;

                    return `
                        <article class="hotel-card" onclick="selectHotel(${index})" data-hotel-index="${index}">
                            <div class="hotel-card-shell">
                                ${imageUrl ? `
                                    <div class="hotel-media">
                                        <img src="${imageUrl}" alt="${escapeHtml(hotel.name || 'Khách sạn')}" onerror="this.closest('.hotel-media').style.display='none'">
                                    </div>
                                ` : ''}
                                <div>
                                        <div class="hotel-header flex items-start justify-between gap-2">
                                            <div>
                                                <div class="hotel-name">${escapeHtml(hotel.name || 'Chưa có tên khách sạn')}</div>
                                                ${hotel.stars ? `<div class="budget-inline-meta">${escapeHtml(String(hotel.stars))} sao · ${hotel.rating || ''}/5 ${hotel.reviews ? `(${hotel.reviews} đánh giá)` : ''}</div>` : ''}
                                            </div>
                                            ${hotel.price_per_night && Number(hotel.price_per_night) > 0
                                                ? `<div class="hotel-price font-mono tabular-nums">${formatCurrency(hotel.price_per_night)} ₫/đêm</div>`
                                                : `<div class="text-xs font-medium text-[var(--text-muted)]">Chưa có thông tin giá</div>`}
                                        </div>
                                        <div class="hotel-meta-list">
                                        ${hotel.hotel_class ? `<span>Hạng ${escapeHtml(hotel.hotel_class)} sao</span>` : ''}
                                        ${hotel.address ? `<span>Địa chỉ: ${escapeHtml(hotel.address)}</span>` : ''}
                                        ${hotel.phone ? `<span>SĐT: ${escapeHtml(hotel.phone)}</span>` : ''}
                                        ${hotel.email ? `<span>Email: ${escapeHtml(hotel.email)}</span>` : ''}
                                        ${hotel.source ? `<span>Nguồn: ${escapeHtml(hotel.source)}</span>` : ''}
                                        ${hotel.website ? `<span><a href="${hotel.website}" target="_blank" onclick="event.stopPropagation();">Website</a></span>` : ''}
                                    </div>
                                    ${hotel.description ? `<p class="budget-inline-meta">${escapeHtml(hotel.description.substring(0, 180))}${hotel.description.length > 180 ? '...' : ''}</p>` : ''}
                                    ${hotel.amenities && hotel.amenities.length > 0 ? `
                                        <div class="hotel-amenities">
                                            ${hotel.amenities.slice(0, 5).map((amenity) => `<span class="hotel-amenity">${escapeHtml(amenity)}</span>`).join('')}
                                        </div>
                                    ` : ''}
                                </div>
                            </div>
                        </article>
                    `;
                }).join('')}
            </div>
        `;
    }

    resultDiv.innerHTML = `
        <div class="step3-shell">
            <div class="step3-grid">
                ${renderStepPanel({
                    icon: 'fa-solid fa-wallet',
                    title: 'Bức tranh ngân sách',
                    subtitle: 'Chi phí được chia theo từng nhóm chính để bạn cân đối nhanh trước khi chốt kế hoạch.',
                    content: budgetHTML
                })}
                ${renderStepPanel({
                    icon: 'fa-solid fa-hotel',
                    title: 'Khách sạn được tuyển chọn',
                    subtitle: 'Chọn một nơi lưu trú nếu bạn muốn Vi Vu ưu tiên gắn vào blueprint cuối cùng.',
                    content: hotelsHTML
                })}
            </div>
        </div>
    `;
}

function formatVndInteger(value, { allowUnknown = false, priceStatus = '' } = {}) {
    if (priceStatus === 'unknown') return 'Chưa xác định';
    if (priceStatus === 'verified_free') return 'Miễn phí';
    if (allowUnknown && (value === null || value === undefined || value === '')) return 'Chưa xác định';
    const num = Math.round(Number(value || 0));
    if (!Number.isFinite(num)) return allowUnknown ? 'Chưa xác định' : '0 ₫';
    return `${num.toLocaleString('vi-VN')} ₫`;
}

function formatVietnameseCategory(raw) {
    const token = String(raw || '').trim().toLowerCase();
    if (!token) return 'Tham quan';
    const map = {
        dia_danh: 'Địa danh',
        nha_hang: 'Ẩm thực',
        khach_san: 'Lưu trú',
        giai_tri: 'Giải trí',
        mua_sam: 'Mua sắm',
        sightseeing: 'Tham quan',
        restaurant: 'Nhà hàng',
        meal: 'Bữa ăn',
        dining: 'Ẩm thực',
        hotel: 'Lưu trú',
        accommodation: 'Lưu trú',
        cultural: 'Văn hóa',
        beach: 'Biển đảo',
        museum: 'Bảo tàng',
        cafe: 'Cà phê',
        shopping: 'Mua sắm',
        wellness: 'Nghỉ dưỡng',
        entertainment: 'Giải trí',
        nature: 'Thiên nhiên',
        thien_nhien_nui_thac: 'Thiên nhiên & Núi thác',
        van_hoa_lich_su: 'Văn hóa & Lịch sử',
        tam_linh: 'Tâm linh',
    };
    if (map[token]) return map[token];
    if (token.includes('_')) return 'Điểm tham quan';
    return raw;
}

function formatVietnamesePeriod(raw) {
    const token = String(raw || '').trim().toLowerCase();
    if (token === 'morning') return 'Buổi sáng';
    if (token === 'afternoon') return 'Buổi chiều';
    if (token === 'evening' || token === 'night') return 'Buổi tối';
    return String(raw || '');
}

function formatVietnameseTransport(raw) {
    const token = String(raw || '').trim().toLowerCase();
    if (!token) return 'Tự chọn';
    const map = {
        car: 'Ô tô cá nhân',
        personal_car: 'Ô tô cá nhân',
        auto: 'Ô tô cá nhân',
        flight: 'Máy bay',
        train: 'Tàu hỏa',
        bus: 'Xe khách',
        long_distance_bus: 'Xe khách',
        city_bus: 'Xe buýt',
        motorbike: 'Xe máy',
        taxi: 'Taxi / Grab',
        grab: 'Grab',
        walking: 'Đi bộ',
        walk: 'Đi bộ',
        'di bo': 'Đi bộ',
    };
    return map[token] || raw;
}

function computeStopDurationLabel(timeStart, timeEnd) {
    const m1 = /^(\d{1,2}):(\d{2})$/.exec(String(timeStart || '').trim());
    const m2 = /^(\d{1,2}):(\d{2})$/.exec(String(timeEnd || '').trim());
    if (!m1 || !m2) return '';
    const mins = (Number(m2[1]) * 60 + Number(m2[2])) - (Number(m1[1]) * 60 + Number(m1[2]));
    if (mins <= 0) return '';
    if (mins >= 60 && mins % 60 === 0) return `${mins / 60} giờ`;
    return `${mins} phút`;
}

function formatPriceProvenanceBadge(rawSource, priceStatus) {
    if (priceStatus === 'unknown') return { label: 'Chưa xác định', cls: 'text-amber-600 dark:text-amber-300' };
    if (priceStatus === 'verified_free') return { label: 'Miễn phí (Đã xác minh)', cls: 'text-[var(--brand-teal)]' };
    const src = String(rawSource || '').trim().toLowerCase();
    if (src === 'verified' || src === 'database') return { label: 'Đã xác minh', cls: 'text-[var(--brand-teal)]' };
    if (src === 'live' || src === 'serpapi') return { label: 'Giá trực tiếp', cls: 'text-[var(--brand-teal)]' };
    if (src === 'unknown') return { label: 'Chưa xác định', cls: 'text-amber-600 dark:text-amber-300' };
    return { label: 'Ước tính', cls: 'text-[var(--text-muted)]' };
}

function displayStep4Result(data) {
    const resultDiv = document.getElementById('step4-result');
    if (!resultDiv) return;

    const workflowMain = document.querySelector('.workflow-main');
    if (workflowMain) workflowMain.classList.add('is-step4-workspace');

    const step4Notice = document.querySelector('#step-4 > .rounded-\\[6px\\]');
    if (step4Notice) step4Notice.style.display = 'none';

    const plan = data.plan || {};
    const structured = (plan.structured_output && typeof plan.structured_output === 'object')
        ? plan.structured_output
        : ((plan.itinerary_json && typeof plan.itinerary_json === 'object') ? plan.itinerary_json : null);

    const costs = data.costs || {};
    const budgetObj = plan.budget || {};
    const budgetAnalytics = structured?.budget_analytics || {};

    const transportCost = Math.round(Number(costs.transport ?? budgetObj.breakdown?.transport ?? budgetAnalytics.transportation_total ?? 0));
    const accommodationCost = Math.round(Number(costs.accommodation ?? budgetObj.breakdown?.accommodation ?? budgetAnalytics.accommodation_total ?? 0));
    const activitiesCost = Math.round(Number(costs.activities ?? budgetObj.breakdown?.entrance_fees ?? budgetObj.breakdown?.activities ?? budgetAnalytics.activities_total ?? 0));
    const diningCost = Math.round(Number(costs.dining ?? budgetObj.breakdown?.food ?? budgetObj.breakdown?.dining ?? budgetAnalytics.food_total ?? 0));
    const computedTotal = transportCost + accommodationCost + activitiesCost + diningCost;
    const totalCost = Math.round(Number(budgetObj.total_cost ?? budgetObj.total_vnd ?? budgetAnalytics.total_cost ?? (computedTotal > 0 ? computedTotal : (costs.total ?? structured?.trip_overview?.total_estimated_cost ?? 0))));

    const travelersCount = Math.max(1, Number(workflowState.step2Data?.travelers || budgetObj.travelers || 1));
    const perPersonCost = Math.round(Number(budgetObj.cost_per_person ?? budgetAnalytics.cost_per_person ?? (totalCost / travelersCount)));
    const budgetLimit = Math.round(Number(budgetObj.budget_limit ?? budgetAnalytics.budget_limit ?? document.getElementById('custom-budget-input')?.value ?? 0));
    const remainingBudget = budgetLimit > 0 ? (budgetLimit - totalCost) : null;
    const isWithinBudget = budgetObj.is_within_budget !== undefined
        ? Boolean(budgetObj.is_within_budget)
        : (budgetLimit <= 0 || totalCost <= budgetLimit);
    const budgetSuggestions = Array.isArray(budgetObj.budget_suggestions) && budgetObj.budget_suggestions.length
        ? budgetObj.budget_suggestions
        : (Array.isArray(budgetAnalytics.budget_suggestions) ? budgetAnalytics.budget_suggestions : []);

    const verifiedCost = Math.round(Number(budgetObj.verified_cost ?? 0));
    const estimatedCost = Math.round(Number(budgetObj.estimated_cost ?? Math.max(0, totalCost - verifiedCost)));
    const unknownCostItems = Array.isArray(budgetObj.unknown_cost_items) ? budgetObj.unknown_cost_items : [];
    const priceSourceRaw = String(budgetObj.price_source || budgetAnalytics.price_source || workflowState.step3Data?.selected_hotel?.price_source || 'estimated').toLowerCase();
    const priceProvenance = formatPriceProvenanceBadge(priceSourceRaw, '');

    const dailyWeatherList = Array.isArray(plan.weather?.daily_forecast) ? plan.weather.daily_forecast : [];
    const validationFindings = Array.isArray(plan.validation?.findings) ? plan.validation.findings : [];
    const itinerary = plan.itinerary || {};
    const structuredDays = Array.isArray(structured?.daily_itinerary) ? structured.daily_itinerary : [];
    const legacyDays = itinerary.daily_plans || itinerary.itinerary || [];
    const dailyPlans = structuredDays.length > 0 ? structuredDays : legacyDays;

    const destination = workflowState.step1Data?.destination?.name || plan.destination || itinerary.destination || 'Điểm đến';
    const originName = workflowState.step1Data?.origin?.name || 'Điểm đi';
    const totalDays = itinerary.total_days || dailyPlans.length || workflowState.step1Data?.days || 1;
    const startDateText = document.getElementById('start-date')?.value || 'Linh hoạt';
    const styleLabel = document.getElementById('travel-style-display')?.value || 'Tiêu chuẩn';
    const selectedHotelObj = workflowState.step3Data?.selected_hotel || plan.selected_hotel || null;
    const selectedHotelName = selectedHotelObj?.name || 'Chưa chọn lưu trú';
    const transportLabel = formatVietnameseTransport(plan.transport?.suggested_method || workflowState.step1Data?.recommended_transport || '');

    // Build lookup for thumbnails, categories, coordinates, and price status
    const placeLookup = new Map();
    [...(plan.activities || []), ...(plan.restaurants || [])].forEach((p) => {
        if (!p || typeof p !== 'object') return;
        const pid = String(p.maDiaDiem || p.place_id || p.id || '').trim();
        const pname = String(p.name || p.tenDiaDiem || '').trim().toLowerCase();
        if (pid) placeLookup.set(`id:${pid}`, p);
        if (pname) placeLookup.set(`name:${pname}`, p);
    });

    window.ViVuPlanner._step4ViewState = {
        data,
        dailyPlans,
        dailyWeatherList,
        validationFindings,
        activeDayIndex: 0,
        placeLookup,
    };

    const pct = (part) => (totalCost > 0 ? Math.max(0, Math.round((part / totalCost) * 100)) : 0);
    const remainingText = remainingBudget === null
        ? 'Không giới hạn'
        : (remainingBudget >= 0 ? formatVndInteger(remainingBudget) : `Vượt ${formatVndInteger(Math.abs(remainingBudget))}`);

    const accommodationDisplay = (accommodationCost > 0)
        ? formatVndInteger(accommodationCost)
        : (selectedHotelObj ? 'Đã chọn (chưa có giá)' : 'Chưa chọn lưu trú');
    const activitiesBudgetDisplay = (activitiesCost === 0 && unknownCostItems.length > 0)
        ? 'Chưa xác định'
        : formatVndInteger(activitiesCost);

    const dayTabsHTML = dailyPlans.map((dp, idx) => {
        const dNum = dp.day || dp.day_number || (idx + 1);
        const isFirst = idx === 0;
        return `
            <button
                type="button"
                role="tab"
                class="s4-day-tab ${isFirst ? 'is-active' : ''}"
                data-day-tab="${idx}"
                aria-selected="${isFirst ? 'true' : 'false'}"
                onclick="selectStep4Day(${idx})"
            >
                Ngày ${dNum}
            </button>
        `;
    }).join('');

    const checklistHTML = (() => {
        const checklist = structured?.packing_checklist;
        if (!checklist) return '';
        const groups = Array.isArray(checklist)
            ? [{ label: 'Hành trang gợi ý', items: checklist }]
            : [
                { label: 'Giấy tờ cần thiết', items: checklist.documents || [] },
                { label: 'Trang phục', items: checklist.clothing || [] },
                { label: 'Y tế & vật dụng', items: checklist.medical || [] },
            ].filter((g) => Array.isArray(g.items) && g.items.length > 0);
        if (!groups.length) return '';
        return `
            <details class="s4-budget-card">
                <summary class="cursor-pointer text-sm font-semibold text-[var(--text-primary)] select-none">
                    Danh sách chuẩn bị hành trang (${groups.reduce((acc, g) => acc + g.items.length, 0)} mục)
                </summary>
                <div class="mt-3 grid grid-cols-1 md:grid-cols-3 gap-4 border-t border-[var(--border-subtle)] pt-3">
                    ${groups.map((g) => `
                        <div>
                            <span class="s4-kpi-label">${escapeHtml(g.label)}</span>
                            <ul class="mt-1.5 space-y-1 text-xs text-[var(--text-secondary)] list-disc pl-4">
                                ${g.items.map((item) => `<li>${escapeHtml(item)}</li>`).join('')}
                            </ul>
                        </div>
                    `).join('')}
                </div>
            </details>
        `;
    })();

    resultDiv.innerHTML = `
        <div class="s4-workspace">
            <section class="s4-header">
                <div class="s4-header-top">
                    <div>
                        <span class="tp-badge tp-badge-primary mb-2">Hành trình hoàn chỉnh · ${escapeHtml(styleLabel)}</span>
                        <h3 class="text-xl font-bold text-[var(--text-primary)]">${escapeHtml(originName)} → ${escapeHtml(destination)}</h3>
                        <p class="mt-1 text-sm text-[var(--text-secondary)]">${escapeHtml(startDateText)} · ${escapeHtml(String(totalDays))} ngày · ${escapeHtml(String(travelersCount))} người</p>
                    </div>
                    <button type="button" class="btn-workflow btn-primary inline-flex items-center gap-2" onclick="saveCurrentTravelPlan()">
                        ${renderWorkflowIcon('check')}
                        <span>Lưu chuyến đi</span>
                    </button>
                </div>
                <div class="s4-kpi-strip">
                    <div class="s4-kpi-cell">
                        <span class="s4-kpi-label">Dự toán (${escapeHtml(priceProvenance.label)})</span>
                        <span class="s4-kpi-value">${formatVndInteger(totalCost)}</span>
                    </div>
                    <div class="s4-kpi-cell">
                        <span class="s4-kpi-label">${remainingBudget !== null && remainingBudget < 0 ? 'Vượt hạn mức' : 'Còn lại'}</span>
                        <span class="s4-kpi-value ${remainingBudget !== null && remainingBudget < 0 ? 'text-amber-600 dark:text-amber-300' : 'text-[var(--brand-teal)]'}">${escapeHtml(remainingText)}</span>
                    </div>
                    <div class="s4-kpi-cell">
                        <span class="s4-kpi-label">Phương tiện</span>
                        <span class="s4-kpi-value">${escapeHtml(transportLabel)}</span>
                    </div>
                    <div class="s4-kpi-cell">
                        <span class="s4-kpi-label">Lưu trú</span>
                        <span class="s4-kpi-value truncate" title="${escapeHtml(selectedHotelName)}">${escapeHtml(selectedHotelName)}</span>
                    </div>
                </div>
            </section>

            <section class="s4-budget-card">
                <div class="flex flex-wrap items-center justify-between gap-2">
                    <div>
                        <h4 class="text-sm font-bold text-[var(--text-primary)]">Phân bổ ngân sách 4 hạng mục</h4>
                        <p class="text-xs text-[var(--text-secondary)]">Bình quân ${formatVndInteger(perPersonCost)} / người · Không tính trùng chi phí ăn uống và tham quan.</p>
                    </div>
                    <div class="flex flex-wrap items-center gap-2 text-xs">
                        <span class="s4-pill text-[var(--brand-teal)]">Đã xác minh: ${formatVndInteger(verifiedCost)}</span>
                        <span class="s4-pill">Ước tính: ${formatVndInteger(estimatedCost)}</span>
                        ${unknownCostItems.length > 0 ? `<span class="s4-pill text-amber-600 dark:text-amber-300">Chưa xác định: ${unknownCostItems.length} điểm</span>` : ''}
                    </div>
                </div>
                <div class="s4-budget-bar-track" aria-hidden="true">
                    <div class="s4-budget-seg" style="width:${pct(transportCost)}%;background:#1B7F79;"></div>
                    <div class="s4-budget-seg" style="width:${pct(accommodationCost)}%;background:#249E96;"></div>
                    <div class="s4-budget-seg" style="width:${pct(diningCost)}%;background:#D4A853;"></div>
                    <div class="s4-budget-seg" style="width:${pct(activitiesCost)}%;background:#64748B;"></div>
                </div>
                <div class="s4-budget-cols">
                    <div class="s4-kpi-cell">
                        <span class="s4-kpi-label">Di chuyển</span>
                        <span class="s4-kpi-value">${formatVndInteger(transportCost)}</span>
                    </div>
                    <div class="s4-kpi-cell">
                        <span class="s4-kpi-label">Lưu trú</span>
                        <span class="s4-kpi-value">${escapeHtml(accommodationDisplay)}</span>
                    </div>
                    <div class="s4-kpi-cell">
                        <span class="s4-kpi-label">Ăn uống</span>
                        <span class="s4-kpi-value">${formatVndInteger(diningCost)}</span>
                    </div>
                    <div class="s4-kpi-cell">
                        <span class="s4-kpi-label">Vé tham quan</span>
                        <span class="s4-kpi-value">${escapeHtml(activitiesBudgetDisplay)}</span>
                    </div>
                </div>
                ${!isWithinBudget ? `
                    <div class="mt-3 rounded-[6px] border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-[var(--text-primary)]" role="alert">
                        <div class="font-bold text-amber-600 dark:text-amber-300">Cảnh báo vượt ngân sách dự kiến</div>
                        <ul class="mt-1 list-disc pl-4 space-y-0.5 text-[var(--text-secondary)]">
                            ${budgetSuggestions.map((s) => `<li>${escapeHtml(s)}</li>`).join('')}
                        </ul>
                    </div>
                ` : ''}
            </section>

            ${dailyPlans.length > 0 ? `
                <section class="s4-day-grid">
                    <div class="min-w-0">
                        <div class="s4-day-tabs" role="tablist" aria-label="Chọn ngày lịch trình">
                            ${dayTabsHTML}
                        </div>
                        <div id="step4-active-day-panel" role="tabpanel"></div>
                    </div>
                    <aside class="s4-map-col min-w-0">
                        <div class="s4-map-card">
                            <div class="mb-2 flex items-center justify-between gap-2">
                                <span id="s4-map-title" class="text-xs font-bold uppercase tracking-wider text-[var(--text-secondary)]">Bản đồ lộ trình · Ngày 1</span>
                                <span class="text-xs text-[var(--text-muted)]">Đồng bộ theo ngày</span>
                            </div>
                            <div id="step4-sync-map"></div>
                            <div class="mt-3 grid grid-cols-3 gap-2 border-t border-[var(--border-subtle)] pt-3">
                                <div class="s4-kpi-cell">
                                    <span class="s4-kpi-label">Hoạt động</span>
                                    <span id="s4-day-stat-stops" class="s4-kpi-value">0 điểm</span>
                                </div>
                                <div class="s4-kpi-cell">
                                    <span class="s4-kpi-label">Quãng đường</span>
                                    <span id="s4-day-stat-distance" class="s4-kpi-value">0 km</span>
                                </div>
                                <div class="s4-kpi-cell">
                                    <span class="s4-kpi-label">Di chuyển</span>
                                    <span id="s4-day-stat-duration" class="s4-kpi-value">0 phút</span>
                                </div>
                            </div>
                            <div class="mt-3 flex flex-wrap gap-2">
                                <button type="button" class="inline-flex min-h-[40px] flex-1 items-center justify-center rounded-[6px] border border-[var(--brand-teal)] bg-[var(--brand-teal-soft)] px-3 py-2 text-xs font-semibold text-[var(--brand-teal)] hover:opacity-90" onclick="optimizeStep4ActiveDayRoute()">
                                    Tối ưu lại tuyến
                                </button>
                                <a id="s4-manual-edit-link" href="/accounts/itineraries/new/" class="inline-flex min-h-[40px] flex-1 items-center justify-center rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-2 text-xs font-semibold text-[var(--text-primary)] hover:border-[var(--brand-teal)]">
                                    Chỉnh sửa thủ công
                                </a>
                            </div>
                        </div>
                    </aside>
                </section>
            ` : renderEmptyState('Chưa có timeline chi tiết theo ngày được tạo ra ở bước này.')}

            ${checklistHTML}
        </div>
    `;

    const saveBtn = document.getElementById('step4-save');
    if (saveBtn && dailyPlans.length > 0) {
        saveBtn.disabled = false;
        saveBtn.setAttribute('aria-disabled', 'false');
    }

    if (dailyPlans.length > 0) {
        selectStep4Day(0);
    }

    const s4Header = resultDiv.querySelector('.s4-header');
    if (s4Header) {
        requestAnimationFrame(() => {
            const rect = s4Header.getBoundingClientRect();
            if (rect.top < 88 || rect.top > window.innerHeight * 0.6) {
                window.scrollTo({ top: Math.max(0, window.scrollY + rect.top - 96), behavior: 'instant' });
            }
        });
    }
}

function selectStep4Day(dayIndex) {
    const state = window.ViVuPlanner._step4ViewState;
    if (!state || !Array.isArray(state.dailyPlans) || !state.dailyPlans.length) return;

    const safeIdx = Math.max(0, Math.min(state.dailyPlans.length - 1, Number(dayIndex || 0)));
    state.activeDayIndex = safeIdx;

    document.querySelectorAll('[data-day-tab]').forEach((tab) => {
        const isTarget = Number(tab.dataset.dayTab) === safeIdx;
        tab.classList.toggle('is-active', isTarget);
        tab.setAttribute('aria-selected', isTarget ? 'true' : 'false');
    });

    const dayPlan = state.dailyPlans[safeIdx];
    const dayNum = dayPlan.day || dayPlan.day_number || (safeIdx + 1);
    const mapTitle = document.getElementById('s4-map-title');
    if (mapTitle) mapTitle.textContent = `Bản đồ lộ trình · Ngày ${dayNum}`;

    const panel = document.getElementById('step4-active-day-panel');
    if (panel) {
        const weather = dayPlan.weather || state.dailyWeatherList[safeIdx] || null;
        const activitiesList = Array.isArray(dayPlan.timeline) && dayPlan.timeline.length
            ? dayPlan.timeline
            : (dayPlan.activities || []);

        let weatherStripHTML = '';
        if (weather && typeof weather === 'object') {
            const isIdeal = weather.is_ideal !== false;
            const statusCls = isIdeal ? 's4-badge-good' : 's4-badge-warn';
            const tMin = weather.temp_min_c != null ? `${weather.temp_min_c}°` : '—';
            const tMax = weather.temp_max_c != null ? `${weather.temp_max_c}°C` : '—';
            weatherStripHTML = `
                <div class="s4-weather-strip" data-day-weather>
                    <div class="flex flex-wrap items-center gap-2 min-w-0">
                        <span class="font-semibold text-[var(--text-primary)]">${escapeHtml(weather.condition || 'Thời tiết')} · ${escapeHtml(tMin)}–${escapeHtml(tMax)}</span>
                        ${weather.rain_probability_pct != null ? `<span class="text-[var(--text-secondary)]">Mưa ${escapeHtml(String(weather.rain_probability_pct))}%</span>` : ''}
                        ${weather.wind_speed_kmh != null ? `<span class="text-[var(--text-secondary)]">Gió ${escapeHtml(String(weather.wind_speed_kmh))} km/h</span>` : ''}
                    </div>
                    <div class="flex flex-wrap items-center gap-2">
                        <span class="s4-pill border ${statusCls}">${escapeHtml(weather.status || (isIdeal ? 'Thời tiết tốt' : 'Thời tiết không lý tưởng'))}</span>
                        ${weather.advice ? `<span class="text-xs text-[var(--text-secondary)]">${escapeHtml(weather.advice)}</span>` : ''}
                    </div>
                </div>
            `;
        }

        const timelineRowsHTML = activitiesList.length > 0 ? activitiesList.map((actItem, idx) => {
            const isObj = actItem && typeof actItem === 'object';
            const pid = isObj ? String(actItem.place_id || actItem.maDiaDiem || '').trim() : '';
            const rawName = isObj
                ? (actItem.activity_name || actItem.activity?.name || actItem.place_name || actItem.name || 'Hoạt động')
                : String(actItem);
            const lookup = state.placeLookup.get(`id:${pid}`) || state.placeLookup.get(`name:${rawName.trim().toLowerCase()}`) || {};

            const timeStart = isObj ? (actItem.time_start || '') : '';
            const timeEnd = isObj ? (actItem.time_end || '') : '';
            const timeRange = (timeStart && timeEnd)
                ? `${timeStart} – ${timeEnd}`
                : formatVietnamesePeriod(isObj ? (actItem.time || actItem.time_slot || '') : '');
            const durationLabel = computeStopDurationLabel(timeStart, timeEnd);
            const descText = isObj ? (actItem.local_hint || actItem.description || actItem.notes || '') : '';
            const combinedStopText = `${rawName} ${descText}`.toLowerCase();
            const isMealStop = isObj && (
                actItem.slot_type === 'meal'
                || actItem.type === 'meal'
                || lookup.category === 'nha_hang'
                || /(nhà hàng|quán ăn|bữa sáng|bữa trưa|bữa tối|hải sản|cơm niêu|phở|bún)/.test(combinedStopText)
            );
            const catLabel = isMealStop
                ? 'Ẩm thực'
                : formatVietnameseCategory(isObj ? (actItem.category || actItem.slot_type || actItem.type || lookup.category || '') : '');
            const thumbUrl = isObj ? (actItem.image_url || lookup.image_url || '') : '';

            const rawCost = isObj ? (actItem.cost ?? actItem.estimated_cost ?? lookup.price_per_person ?? lookup.price) : null;
            const pStatus = isObj ? (actItem.price_status || lookup.price_status || '') : '';
            const pSource = isObj ? (actItem.price_source || lookup.price_source || '') : '';
            const prov = formatPriceProvenanceBadge(pSource, pStatus);

            let unifiedPriceText = '';
            let priceBadgeCls = '';
            if (isMealStop) {
                const mealCost = Number(rawCost || 0) > 0 ? Number(rawCost) : 150000;
                unifiedPriceText = `${formatVndInteger(mealCost)} · Ước tính`;
            } else if (rawCost === null || rawCost === undefined || pStatus === 'unknown') {
                unifiedPriceText = 'Giá vé: Chưa xác định';
                priceBadgeCls = 's4-badge-warn';
            } else if (Number(rawCost) === 0) {
                unifiedPriceText = (pStatus === 'verified_free' || prov.label === 'Đã xác minh')
                    ? 'Miễn phí · Đã xác minh'
                    : 'Miễn phí · Ước tính';
                priceBadgeCls = (pStatus === 'verified_free' || prov.label === 'Đã xác minh') ? 's4-badge-verified' : '';
            } else {
                unifiedPriceText = `${formatVndInteger(rawCost)} · ${prov.label}`;
            }

            const stopFindings = state.validationFindings.filter(
                (f) => Number(f.day) === Number(dayNum) && Number(f.item_index) === idx && f.severity !== 'UNKNOWN'
            );
            const badgeHTML = stopFindings.map((f) => {
                const cls = f.severity === 'ERROR' ? 's4-badge-adjusted' : 's4-badge-warn';
                return `<span class="s4-pill ${cls}" title="${escapeHtml(f.message || '')}">${escapeHtml(f.auto_repaired ? 'Đã tự điều chỉnh giờ' : 'Cần rà soát')}</span>`;
            }).join('');

            const nextConnector = (idx < activitiesList.length - 1 && isObj && actItem.transport_to_next)
                ? (() => {
                    const tr = actItem.transport_to_next;
                    const modeTxt = formatVietnameseTransport(tr.mode || 'taxi');
                    const mins = Number(tr.duration_mins || 0);
                    const dist = Number(tr.distance_km || 0);
                    if (!mins && !dist) return '';
                    return `<div class="s4-connector">↓ ${escapeHtml(modeTxt)}${dist > 0 ? ` · ${dist} km` : ''}${mins > 0 ? ` · ~${mins} phút` : ''}</div>`;
                })()
                : '';

            return `
                <div class="s4-stop-row">
                    <span class="s4-stop-num">${idx + 1}</span>
                    <div class="min-w-0 flex-1">
                        <div class="flex flex-wrap items-center gap-2 text-xs text-[var(--text-secondary)]">
                            ${timeRange ? `<span class="font-semibold text-[var(--text-primary)] font-mono tabular-nums">${escapeHtml(timeRange)}</span>` : ''}
                            <span class="s4-pill">${escapeHtml(catLabel)}</span>
                            ${durationLabel ? `<span class="text-[var(--text-muted)]">${escapeHtml(durationLabel)}</span>` : ''}
                            <span class="s4-pill font-mono tabular-nums ${priceBadgeCls}">${escapeHtml(unifiedPriceText)}</span>
                            ${badgeHTML}
                        </div>
                        <div class="mt-1 text-sm font-bold text-[var(--text-primary)]">${escapeHtml(rawName)}</div>
                        ${descText ? `<p class="mt-1 text-xs leading-relaxed text-[var(--text-secondary)]">${escapeHtml(descText)}</p>` : ''}
                    </div>
                    ${thumbUrl ? `<img src="${escapeHtml(thumbUrl)}" alt="${escapeHtml(rawName)}" class="s4-stop-thumb" onerror="this.style.display='none'">` : ''}
                </div>
                ${nextConnector}
            `;
        }).join('') : `<div class="p-4 text-sm text-[var(--text-secondary)]">Chưa có hoạt động được xếp cho ngày này.</div>`;

        panel.innerHTML = `
            ${weatherStripHTML}
            <div class="s4-timeline">
                ${timelineRowsHTML}
            </div>
        `;
    }

    const mapHolder = document.getElementById('step4-sync-map');
    if (mapHolder && typeof window.vivuSyncStep4DayMap === 'function') {
        const enrichedDay = {
            ...dayPlan,
            timeline: (Array.isArray(dayPlan.timeline) && dayPlan.timeline.length ? dayPlan.timeline : (dayPlan.activities || [])).map((st) => {
                if (!st || typeof st !== 'object') return st;
                const pid = String(st.place_id || st.maDiaDiem || '').trim();
                const pname = String(st.activity_name || st.name || '').trim().toLowerCase();
                const lk = state.placeLookup.get(`id:${pid}`) || state.placeLookup.get(`name:${pname}`) || {};
                return {
                    ...st,
                    lat: st.lat ?? st.latitude ?? st.viDo ?? lk.latitude ?? lk.viDo,
                    lng: st.lng ?? st.longitude ?? st.kinhDo ?? lk.longitude ?? lk.kinhDo,
                };
            }),
        };
        window.vivuSyncStep4DayMap(mapHolder, enrichedDay, safeIdx, (metrics) => {
            const stopsEl = document.getElementById('s4-day-stat-stops');
            const distEl = document.getElementById('s4-day-stat-distance');
            const durEl = document.getElementById('s4-day-stat-duration');
            if (stopsEl) stopsEl.textContent = `${metrics.stopCount} điểm`;
            if (distEl) distEl.textContent = `${metrics.totalDistanceKm} km`;
            if (durEl) durEl.textContent = `${metrics.totalTravelMins} phút`;
        });
    }
}

function optimizeStep4ActiveDayRoute() {
    const state = window.ViVuPlanner._step4ViewState;
    if (!state || !Array.isArray(state.dailyPlans)) return;
    const dayPlan = state.dailyPlans[state.activeDayIndex];
    if (!dayPlan || !Array.isArray(dayPlan.timeline) || dayPlan.timeline.length < 3) {
        selectStep4Day(state.activeDayIndex);
        return;
    }

    // Simple nearest-neighbor reorder preserving first stop for unlocked coordinates
    const items = dayPlan.timeline.slice();
    const getPt = (st) => {
        const pid = String(st?.place_id || '').trim();
        const pname = String(st?.activity_name || st?.name || '').trim().toLowerCase();
        const lk = state.placeLookup.get(`id:${pid}`) || state.placeLookup.get(`name:${pname}`) || {};
        const lat = Number(st?.lat ?? st?.latitude ?? st?.viDo ?? lk.latitude ?? lk.viDo);
        const lng = Number(st?.lng ?? st?.longitude ?? st?.kinhDo ?? lk.longitude ?? lk.kinhDo);
        return (Number.isFinite(lat) && Number.isFinite(lng)) ? [lat, lng] : null;
    };

    const ordered = [items.shift()];
    while (items.length) {
        const lastPt = getPt(ordered[ordered.length - 1]);
        let bestIdx = 0;
        if (lastPt) {
            let bestDist = Infinity;
            items.forEach((cand, idx) => {
                const pt = getPt(cand);
                if (!pt) return;
                const d = Math.hypot(pt[0] - lastPt[0], pt[1] - lastPt[1]);
                if (d < bestDist) {
                    bestDist = d;
                    bestIdx = idx;
                }
            });
        }
        ordered.push(items.splice(bestIdx, 1)[0]);
    }
    dayPlan.timeline = ordered;
    selectStep4Day(state.activeDayIndex);
}

function toggleDay(dayId) {
    const content = document.getElementById(dayId);
    const icon = document.getElementById(`icon-${dayId}`);
    if (!content || !icon) return;

    if (content.style.display === 'none') {
        content.style.display = 'block';
        icon.innerHTML = renderWorkflowIcon('chevron-up');
        icon.style.transform = 'rotate(0deg)';
        window.vivuInvalidateDayMap?.(dayId);
    } else {
        content.style.display = 'none';
        icon.innerHTML = renderWorkflowIcon('chevron-down');
        icon.style.transform = 'rotate(0deg)';
    }
}

// =============================================================================
// 3. Safe Fallback Blueprint & Save Helper
// =============================================================================
function buildSafeFallbackStep4Data(payload, reason = 'Vi Vu chưa trả về JSON hoàn chỉnh nên hệ thống dùng blueprint an toàn để bạn tiếp tục.') {
    const totalDays = Math.max(1, Number(payload.duration_days || 1));
    const destinationName = payload.destination_location?.name || payload.destination || 'Điểm đến';
    const originName = payload.start_location?.name || payload.origin || 'Điểm đi';
    const travelStyle = payload.travel_style || 'standard';
    const budget = workflowState.step3Data?.budget || {};
    const breakdown = budget.breakdown || {};
    const total = Number(budget.total_vnd || 0);

    const startDate = payload.start_date || normalizeDateToIso(document.getElementById('start-date')?.value || '');
    const dailyPlans = Array.from({ length: totalDays }, (_, index) => {
        const currentDate = new Date(startDate || new Date().toISOString().slice(0, 10));
        if (!Number.isNaN(currentDate.getTime())) {
            currentDate.setDate(currentDate.getDate() + index);
        }

        return {
            day: index + 1,
            date: Number.isNaN(currentDate.getTime()) ? '' : currentDate.toISOString().slice(0, 10),
            theme: index === 0 ? 'Khởi động hành trình' : `Khám phá ${destinationName}`,
            activities: [
                {
                    time: 'Sáng',
                    activity: { name: `Di chuyển từ ${originName} đến ${destinationName}` },
                    description: 'Ưu tiên kiểm tra thời tiết, nhận phòng và chốt tuyến tham quan gần nhau để hành trình mượt hơn.'
                },
                {
                    time: 'Chiều',
                    activity: { name: `Khám phá các điểm nổi bật phù hợp phong cách ${travelStyle}` },
                    description: 'Đây là lịch trình an toàn tạm thời để bạn có thể tiếp tục thao tác khi phản hồi AI chính chưa sẵn sàng.'
                },
                {
                    time: 'Tối',
                    activity: { name: `Thưởng thức ẩm thực địa phương tại ${destinationName}` },
                    description: 'Nên ưu tiên khu vực trung tâm hoặc gần nơi lưu trú để tối ưu thời gian di chuyển.'
                }
            ],
            meals: {
                lunch: `Bữa trưa gợi ý tại ${destinationName}`,
                dinner: `Bữa tối đặc trưng tại ${destinationName}`
            },
            tips: [
                reason,
                'Bạn vẫn có thể lưu lịch trình này hoặc thử tạo lại để nhận phiên bản AI đầy đủ hơn.'
            ]
        };
    });

    return {
        status: 'success',
        is_fallback: true,
        fallback_reason: reason,
        plan: {
            transport: workflowState.step2Data?.transport || {},
            selected_hotel: workflowState.step3Data?.selected_hotel || null,
            hotels: workflowState.step3Data?.hotels || [],
            activities: [],
            restaurants: [],
            budget: budget,
            itinerary: {
                destination: destinationName,
                total_days: totalDays,
                daily_plans: dailyPlans
            },
            itinerary_json: {
                destination: destinationName,
                travel_style: travelStyle,
                daily_plans: dailyPlans
            },
            itinerary_description: reason
        },
        costs: {
            transport: Number(breakdown.transport || 0),
            accommodation: Number(breakdown.accommodation || 0),
            activities: Number(breakdown.activities || 0),
            dining: Number(breakdown.dining || 0),
            total
        }
    };
}

function buildCanonicalFullPlanForSave(payload, step4Data) {
    const planObj = step4Data?.plan || {};
    const existing = planObj.structured_output || planObj.itinerary_json;
    if (
        existing &&
        typeof existing === 'object' &&
        existing.trip_overview &&
        Array.isArray(existing.daily_itinerary) &&
        existing.daily_itinerary.length > 0 &&
        existing.budget_analytics &&
        existing.packing_checklist
    ) {
        return existing;
    }

    const dailyPlans = planObj.itinerary?.daily_plans || planObj.itinerary?.itinerary || [];
    const costs = step4Data?.costs || {};
    const totalDays = Math.max(1, Number(payload.days || payload.duration_days || dailyPlans.length || 1));
    const baseDateStr = payload.start_date || normalizeDateToIso(document.getElementById('start-date')?.value || '') || new Date().toISOString().slice(0, 10);

    const dailyItinerary = (dailyPlans.length ? dailyPlans : Array.from({ length: totalDays }, (_, i) => ({ day: i + 1 }))).map((d, idx) => {
        const dt = new Date(baseDateStr);
        if (!Number.isNaN(dt.getTime())) dt.setDate(dt.getDate() + idx);
        const dateStr = d.date || (Number.isNaN(dt.getTime()) ? baseDateStr : dt.toISOString().slice(0, 10));
        const rawItems = Array.isArray(d.timeline) && d.timeline.length ? d.timeline : (d.activities || []);
        const timeline = rawItems.map((item, itemIdx) => {
            const act = typeof item === 'object' ? (item.activity || {}) : {};
            const actName = typeof item === 'string'
                ? item
                : (item.activity_name || (typeof act === 'string' ? act : (act.name || `Hoạt động ${itemIdx + 1}`)));
            return {
                time_slot: item?.time_slot || item?.time || (itemIdx === 0 ? '08:30 - 11:00' : itemIdx === 1 ? '14:00 - 17:00' : '18:30 - 20:30'),
                maDiaDiem: String(item?.maDiaDiem || act?.maDiaDiem || ''),
                activity_name: actName,
                estimated_cost: Math.max(0, Math.round(Number(item?.estimated_cost || act?.cost_vnd || 0))),
                transit_to_next: item?.transit_to_next || { mode: 'Di chuyển tự túc', distance_km: 2.5, duration_minutes: 10 },
                local_hint: item?.local_hint || item?.description || 'Kiểm tra giờ mở cửa trước khi ghé.',
                plan_b_fallback: item?.plan_b_fallback || { alternative_activity: 'Tham quan điểm trong nhà gần trung tâm', reason: 'Dự phòng thời tiết' }
            };
        });
        return {
            day: Number(d.day || idx + 1),
            date: dateStr,
            theme: d.theme || `Khám phá ${payload.destination || 'điểm đến'} ngày ${idx + 1}`,
            route_flow: Array.isArray(d.route_flow) ? d.route_flow : [],
            timeline
        };
    });

    const acc = Math.max(0, Math.round(Number(costs.accommodation || 0)));
    const trn = Math.max(0, Math.round(Number(costs.transport || 0)));
    const din = Math.max(0, Math.round(Number(costs.dining || 0)));
    const actCost = Math.max(0, Math.round(Number(costs.activities || 0)));
    const tot = Math.max(acc + trn + din + actCost, Math.round(Number(costs.total || 0)));

    return {
        trip_overview: {
            total_distance_km: Number(workflowState.step1Data?.distance_km || 50),
            total_estimated_cost: tot,
            fitness_level_required: 'Trung bình'
        },
        daily_itinerary: dailyItinerary,
        budget_analytics: {
            accommodation_total: acc,
            transportation_total: trn,
            food_total: din,
            activities_total: actCost,
            emergency_buffer: Math.round(tot * 0.1)
        },
        packing_checklist: {
            documents: ['CCCD/CMND', 'Giấy phép lái xe (nếu tự lái)'],
            clothing: ['Trang phục thoáng nhẹ', 'Giày đi bộ thoải mái'],
            medical: ['Thuốc cá nhân cơ bản', 'Kem chống nắng']
        }
    };
}

async function saveTravelPlanToAccount(payload, step4Data) {
    const canonicalPlan = buildCanonicalFullPlanForSave(payload, step4Data);
    const response = await fetch('/api/v1/travel-plans/save/', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': getCookie('csrftoken')
        },
        body: JSON.stringify({
            origin: payload.origin,
            destination: payload.destination,
            start_date: payload.start_date,
            days: payload.days,
            travelers: payload.travelers,
            travel_style: payload.travel_style,
            start_location: payload.start_location,
            destination_location: payload.destination_location,
            plan: canonicalPlan,
            costs: step4Data?.costs || {}
        })
    });

    await guardProtectedResponse(response);
    const data = await parseJsonResponse(response, 'Phản hồi lưu lịch trình không phải JSON hợp lệ.');
    return { ok: response.ok, status: response.status, data };
}

async function saveCurrentTravelPlan() {
    const saveBtn = document.getElementById('step4-save');
    const statusBox = document.getElementById('step4-save-status');
    const payload = buildStep4GenerationPayload();

    if (!workflowState.step4Data?.plan) {
        showErrorModal('Chưa có dữ liệu lịch trình để lưu.');
        return;
    }

    const originalHtml = saveBtn ? saveBtn.innerHTML : '';
    if (saveBtn) {
        saveBtn.disabled = true;
        saveBtn.setAttribute('aria-disabled', 'true');
        saveBtn.innerHTML = '<span class="loading-spinner"></span> Đang lưu...';
    }

    try {
        const result = await saveTravelPlanToAccount(payload, workflowState.step4Data);
        if (result.ok && result.data?.status === 'success') {
            const tripId = result.data.maLichTrinh || result.data.trip_id;
            const manualLink = document.getElementById('s4-manual-edit-link');
            if (manualLink && tripId) {
                manualLink.href = `/accounts/itineraries/${encodeURIComponent(tripId)}/edit/`;
            }
            if (statusBox) {
                const editLink = tripId
                    ? `<a href="/accounts/itineraries/${encodeURIComponent(tripId)}/edit/" class="underline font-semibold text-[var(--brand-teal)] ml-2">Chỉnh sửa chi tiết</a>`
                    : '';
                statusBox.innerHTML = `<strong>Đã lưu chuyến đi thành công!</strong> <a href="/trips" class="underline font-semibold text-[var(--brand-teal)] ml-1">Xem danh sách chuyến đi</a>${editLink}`;
                statusBox.hidden = false;
            }
            if (saveBtn) {
                saveBtn.innerHTML = `${renderWorkflowIcon('check')} Đã lưu chuyến đi`;
            }
            showErrorModal('Lịch trình đã được lưu vào tài khoản của bạn.', 'success');
            return result;
        }
        throw new Error(result.data?.error || 'Không thể lưu lịch trình vào tài khoản.');
    } catch (error) {
        if (!isProtectedFlowError(error)) {
            showErrorModal(error.message || 'Không thể lưu lịch trình lúc này.');
        }
        if (saveBtn) {
            saveBtn.disabled = false;
            saveBtn.setAttribute('aria-disabled', 'false');
            saveBtn.innerHTML = originalHtml || 'Lưu chuyến đi';
        }
        return null;
    }
}

// =============================================================================
// 4. Namespace & Global Exports
// =============================================================================
Object.assign(window.ViVuPlanner, {
    renderEmptyState,
    renderWorkflowIcon,
    renderStepPanel,
    renderStep4LoadingState,
    displayStep1Result,
    displayStep2Result,
    displayStep3Result,
    displayStep4Result,
    selectStep4Day,
    optimizeStep4ActiveDayRoute,
    toggleDay,
    buildSafeFallbackStep4Data,
    buildCanonicalFullPlanForSave,
    saveTravelPlanToAccount,
    saveCurrentTravelPlan
});

window.toggleDay = toggleDay;
window.selectStep4Day = selectStep4Day;
window.optimizeStep4ActiveDayRoute = optimizeStep4ActiveDayRoute;
window.saveCurrentTravelPlan = saveCurrentTravelPlan;
