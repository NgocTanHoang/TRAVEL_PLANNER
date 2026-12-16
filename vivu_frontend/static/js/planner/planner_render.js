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
    const nightsCount = Math.max(1, Number(totalDays || 1) > 1 ? Number(totalDays) - 1 : 1);
    const shoppingCost = Math.round(Number(structured?.specialty_shopping_budget?.suggested_vnd ?? budgetAnalytics.shopping_total ?? 0));
    const reserveCost = Math.round(Number(budgetAnalytics.emergency_buffer ?? Math.round(Math.max(0, totalCost) * 0.05)));
    const localFoodHighlights = Array.isArray(structured?.local_food_highlights) ? structured.local_food_highlights : [];
    const routeLegs = Array.isArray(structured?.route_legs) && structured.route_legs.length
        ? structured.route_legs
        : (Array.isArray(plan?.transport?.legs) ? plan.transport.legs : []);
    const totalRouteDist = routeLegs.reduce((acc, l) => acc + Number(l?.distance_km || 0), 0);
    const feasibilityWarning = structured?.feasibility_warning || plan?.feasibility_warning || null;
    const comparisonAlt = structured?.comparison_alternative || plan?.comparison_alternative || null;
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

    window.ViVuPlanner._step4ViewState.budgetMeta = {
        totalCost: Number(totalCost || 0),
        transportCost: Number(transportCost || 0),
        accommodationCost: Number(accommodationCost || 0),
        diningCost: Number(diningCost || 0),
        activitiesCost: Number(activitiesCost || 0),
        shoppingCost: Number(shoppingCost || 0),
        reserveCost: Number(reserveCost || 0),
        nightsCount: nightsCount,
        travelersCount: travelersCount,
        budgetLimit: budgetLimit,
        sliderTargets: {
            hotelPerNight: Math.round(Number(accommodationCost || 0) / nightsCount),
            diningPerMeal: Math.round(Number(diningCost || 0) / Math.max(1, Number(totalDays || 1) * 2)),
        },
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
                        <span id="s4-total-cost-val" class="s4-kpi-value">${formatVndInteger(totalCost)}</span>
                    </div>
                    <div class="s4-kpi-cell">
                        <span id="s4-remaining-label" class="s4-kpi-label">${remainingBudget !== null && remainingBudget < 0 ? 'Vượt hạn mức' : 'Còn lại'}</span>
                        <span id="s4-remaining-val" class="s4-kpi-value ${remainingBudget !== null && remainingBudget < 0 ? 'text-amber-600 dark:text-amber-300' : 'text-[var(--brand-teal)]'}">${escapeHtml(remainingText)}</span>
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
                        <h4 class="text-sm font-bold text-[var(--text-primary)]">Phân bổ &amp; Mô phỏng ngân sách</h4>
                        <p class="text-xs text-[var(--text-secondary)]">Bình quân <span id="s4-per-person-val" class="font-mono tabular-nums font-semibold text-[var(--text-primary)]">${formatVndInteger(perPersonCost)}</span> / người · Điều chỉnh thanh trượt để lọc gợi ý đổi điểm theo ngân sách mới.</p>
                    </div>
                    <div class="flex flex-wrap items-center gap-2 text-xs">
                        <span class="s4-pill text-[var(--brand-teal)]">Đã xác minh: ${formatVndInteger(verifiedCost)}</span>
                        <span class="s4-pill">Ước tính: ${formatVndInteger(estimatedCost)}</span>
                        ${unknownCostItems.length > 0 ? `<span class="s4-pill text-amber-600 dark:text-amber-300">Chưa xác định: ${unknownCostItems.length} điểm</span>` : ''}
                    </div>
                </div>
                <div class="s4-sim-layout mt-3">
                    <div class="s4-donut-wrap">
                        <svg id="s4-budget-donut-svg" viewBox="0 0 108 108" class="s4-donut-svg" aria-label="Biểu đồ phân bổ ngân sách">
                            <circle cx="54" cy="54" r="40" fill="none" stroke="var(--border-subtle)" stroke-width="12"></circle>
                        </svg>
                        <div class="s4-donut-center">
                            <span class="text-[10px] uppercase tracking-wider text-[var(--text-muted)]">Dự toán</span>
                            <span id="s4-donut-total" class="text-xs font-bold font-mono tabular-nums text-[var(--text-primary)]">${formatVndInteger(totalCost)}</span>
                        </div>
                    </div>
                    <div class="min-w-0 flex-1 space-y-2.5">
                        <div id="s4-budget-seg-bar" class="s4-budget-bar-track" aria-hidden="true">
                            <div class="s4-budget-seg" data-seg="transport" style="width:${pct(transportCost)}%;background:#1B7F79;"></div>
                            <div class="s4-budget-seg" data-seg="accommodation" style="width:${pct(accommodationCost)}%;background:#249E96;"></div>
                            <div class="s4-budget-seg" data-seg="dining" style="width:${pct(diningCost)}%;background:#D4A853;"></div>
                            <div class="s4-budget-seg" data-seg="activities" style="width:${pct(activitiesCost)}%;background:#64748B;"></div>
                            <div class="s4-budget-seg" data-seg="shopping" style="width:${pct(shoppingCost)}%;background:#0EA5E9;"></div>
                            <div class="s4-budget-seg" data-seg="reserve" style="width:${pct(reserveCost)}%;background:#94A3B8;"></div>
                        </div>
                        <div class="s4-budget-cols s4-budget-cols-6">
                            <div class="s4-kpi-cell">
                                <span class="s4-kpi-label">Di chuyển &amp; cầu đường</span>
                                <span id="s4-budget-transport-val" class="s4-kpi-value">${formatVndInteger(transportCost)}</span>
                            </div>
                            <div class="s4-kpi-cell">
                                <span class="s4-kpi-label">Lưu trú</span>
                                <span id="s4-budget-accommodation-val" class="s4-kpi-value">${escapeHtml(accommodationDisplay)}</span>
                            </div>
                            <div class="s4-kpi-cell">
                                <span class="s4-kpi-label">Ăn uống &amp; cà phê</span>
                                <span id="s4-budget-dining-val" class="s4-kpi-value">${formatVndInteger(diningCost)}</span>
                            </div>
                            <div class="s4-kpi-cell">
                                <span class="s4-kpi-label">Vé tham quan</span>
                                <span id="s4-budget-activities-val" class="s4-kpi-value">${escapeHtml(activitiesBudgetDisplay)}</span>
                            </div>
                            <div class="s4-kpi-cell">
                                <span class="s4-kpi-label">Mua sắm đặc sản</span>
                                <span id="s4-budget-shopping-val" class="s4-kpi-value">${formatVndInteger(shoppingCost)}</span>
                            </div>
                            <div class="s4-kpi-cell">
                                <span class="s4-kpi-label">Dự phòng</span>
                                <span id="s4-budget-reserve-val" class="s4-kpi-value">${formatVndInteger(reserveCost)}</span>
                            </div>
                        </div>
                    </div>
                </div>
                <div id="s4-budget-simulator" class="s4-sim-sliders">
                    <div class="s4-slider-item">
                        <div class="s4-slider-head">
                            <label for="s4-slider-accommodation">Lưu trú / đêm (${nightsCount} đêm)</label>
                            <span id="s4-slider-accommodation-readout" class="font-mono tabular-nums">${formatVndInteger(Math.round(accommodationCost / nightsCount))}</span>
                        </div>
                        <input type="range" id="s4-slider-accommodation" min="0" max="${Math.max(5000000, Math.round((accommodationCost / nightsCount) * 2.5))}" step="50000" value="${Math.round(accommodationCost / nightsCount)}">
                    </div>
                    <div class="s4-slider-item">
                        <div class="s4-slider-head">
                            <label for="s4-slider-dining">Ăn uống &amp; cà phê</label>
                            <span id="s4-slider-dining-readout" class="font-mono tabular-nums">${formatVndInteger(diningCost)}</span>
                        </div>
                        <input type="range" id="s4-slider-dining" min="0" max="${Math.max(4000000, Math.round(diningCost * 2.5))}" step="50000" value="${diningCost}">
                    </div>
                    <div class="s4-slider-item">
                        <div class="s4-slider-head">
                            <label for="s4-slider-transport">Di chuyển &amp; cầu đường</label>
                            <span id="s4-slider-transport-readout" class="font-mono tabular-nums">${formatVndInteger(transportCost)}</span>
                        </div>
                        <input type="range" id="s4-slider-transport" min="0" max="${Math.max(4000000, Math.round(transportCost * 2.5))}" step="50000" value="${transportCost}">
                    </div>
                    <div class="s4-slider-item">
                        <div class="s4-slider-head">
                            <label for="s4-slider-shopping">Mua sắm đặc sản</label>
                            <span id="s4-slider-shopping-readout" class="font-mono tabular-nums">${formatVndInteger(shoppingCost)}</span>
                        </div>
                        <input type="range" id="s4-slider-shopping" min="0" max="${Math.max(3000000, Math.round(shoppingCost * 3))}" step="50000" value="${shoppingCost}">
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

            ${(routeLegs.length > 1 || totalRouteDist > 180) ? `
                <section id="s4-route-legs-card" class="s4-budget-card">
                    <div class="flex flex-wrap items-center justify-between gap-2 mb-2.5">
                        <div>
                            <h4 class="text-sm font-bold text-[var(--text-primary)]">Tổng quan tuyến hành trình</h4>
                            <p class="text-xs text-[var(--text-secondary)]">Tổng quãng đường ${totalRouteDist.toFixed(1)} km qua ${routeLegs.length} chặng di chuyển.</p>
                        </div>
                        <span class="s4-pill font-mono tabular-nums">${routeLegs.length} chặng</span>
                    </div>
                    <div class="overflow-x-auto">
                        <table class="s4-route-table">
                            <thead>
                                <tr>
                                    <th>Chặng</th>
                                    <th>Quãng đường</th>
                                    <th>Thời gian (gồm nghỉ)</th>
                                    <th>Số đêm</th>
                                    <th>Nguồn dữ liệu</th>
                                </tr>
                            </thead>
                            <tbody>
                                ${routeLegs.map((leg) => {
                                    const d = Number(leg.distance_km || 0);
                                    const rawHrs = Number(leg.duration_hours ?? (Number(leg.duration_minutes || 0) / 60));
                                    const withBuffer = rawHrs + (d > 180 ? 0.5 : 0);
                                    const h = Math.floor(withBuffer);
                                    const m = Math.round((withBuffer - h) * 60);
                                    const srcLabel = leg.distance_source === 'road_api' ? 'OSRM' : 'Ước tính đường chim bay';
                                    const srcCls = leg.distance_source === 'road_api' ? 'is-osrm' : 'is-est';
                                    return `
                                        <tr>
                                            <td class="font-semibold text-[var(--text-primary)]">${escapeHtml(leg.from || '')} → ${escapeHtml(leg.to || '')}</td>
                                            <td class="font-mono tabular-nums">${d.toFixed(1)} km</td>
                                            <td class="font-mono tabular-nums">${h}g ${m}p</td>
                                            <td class="font-mono tabular-nums">${Number(leg.nights || 0)} đêm</td>
                                            <td><span class="s4-source-badge ${srcCls}">${srcLabel}</span></td>
                                        </tr>
                                    `;
                                }).join('')}
                            </tbody>
                        </table>
                    </div>
                </section>
            ` : ''}

            ${feasibilityWarning && comparisonAlt ? `
                <section id="s4-feasibility-card" class="s4-feasibility-card" role="region" aria-label="Đánh giá tính khả thi lịch trình">
                    <div class="flex flex-wrap items-start justify-between gap-3">
                        <div class="min-w-0 flex-1">
                            <span class="s4-feasibility-kicker">Khuyến nghị nhịp độ</span>
                            <h4 class="text-sm font-bold text-[var(--text-primary)] mt-1">${escapeHtml(feasibilityWarning.title || 'Cảnh báo lịch trình di chuyển dày')}</h4>
                            <p class="text-xs leading-relaxed text-[var(--text-secondary)] mt-1">${escapeHtml(feasibilityWarning.reason || '')}</p>
                            <p class="text-xs font-medium text-[var(--text-primary)] mt-1.5">${escapeHtml(comparisonAlt.action_summary || '')}</p>
                        </div>
                        ${comparisonAlt.dropped_stop ? `
                            <button type="button" id="s4-apply-relaxed-btn" class="btn-workflow btn-primary text-xs shrink-0" onclick="applyRelaxedRouteAlternative()">
                                Áp dụng phương án thư thả hơn
                            </button>
                        ` : ''}
                    </div>
                    <div class="overflow-x-auto mt-3">
                        <table class="s4-route-table">
                            <thead>
                                <tr>
                                    <th>Chỉ số so sánh</th>
                                    <th>${escapeHtml(comparisonAlt.current?.label || 'Phương án hiện tại')}</th>
                                    <th>${escapeHtml(comparisonAlt.relaxed?.label || 'Phương án thư thả hơn')}</th>
                                </tr>
                            </thead>
                            <tbody>
                                <tr>
                                    <td>Tổng quãng đường</td>
                                    <td class="font-mono tabular-nums">${Number(comparisonAlt.current?.total_distance_km || 0).toFixed(1)} km</td>
                                    <td class="font-mono tabular-nums text-[var(--brand-teal)] font-semibold">${Number(comparisonAlt.relaxed?.total_distance_km || 0).toFixed(1)} km</td>
                                </tr>
                                <tr>
                                    <td>Thời gian di chuyển</td>
                                    <td class="font-mono tabular-nums">${Number(comparisonAlt.current?.total_transit_hours || 0).toFixed(1)} giờ (${Number(comparisonAlt.current?.avg_transit_hours_per_day || 0).toFixed(1)}g/ngày)</td>
                                    <td class="font-mono tabular-nums text-[var(--brand-teal)] font-semibold">${Number(comparisonAlt.relaxed?.total_transit_hours || 0).toFixed(1)} giờ (${Number(comparisonAlt.relaxed?.avg_transit_hours_per_day || 0).toFixed(1)}g/ngày)</td>
                                </tr>
                                <tr>
                                    <td>Độ thân thiện trẻ em</td>
                                    <td>${escapeHtml(comparisonAlt.current?.child_friendliness || '')}</td>
                                    <td class="text-[var(--brand-teal)] font-semibold">${escapeHtml(comparisonAlt.relaxed?.child_friendliness || '')}</td>
                                </tr>
                                <tr>
                                    <td>Ước tính ngân sách</td>
                                    <td class="font-mono tabular-nums">${escapeHtml(comparisonAlt.current?.estimated_budget_range || '')}</td>
                                    <td class="font-mono tabular-nums">${escapeHtml(comparisonAlt.relaxed?.estimated_budget_range || '')}</td>
                                </tr>
                                <tr>
                                    <td>Thời lượng đề xuất</td>
                                    <td>${escapeHtml(comparisonAlt.current?.recommended_min_days || '')}</td>
                                    <td class="text-[var(--brand-teal)] font-semibold">${escapeHtml(comparisonAlt.relaxed?.recommended_min_days || '')}</td>
                                </tr>
                            </tbody>
                        </table>
                    </div>
                </section>
            ` : ''}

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

            ${localFoodHighlights.length > 0 ? `
                <section id="s4-local-food-section" class="s4-budget-card">
                    <div class="flex flex-wrap items-center justify-between gap-2 mb-3">
                        <div>
                            <h4 class="text-sm font-bold text-[var(--text-primary)]">Ẩm thực địa phương &amp; Đặc sản</h4>
                            <p class="text-xs text-[var(--text-secondary)]">Gợi ý quán ăn và đặc sản đối chiếu tại ${escapeHtml(destination)}.</p>
                        </div>
                        <span class="s4-pill font-mono tabular-nums">${localFoodHighlights.length} gợi ý</span>
                    </div>
                    <div class="s4-food-grid">
                        ${localFoodHighlights.map((f) => `
                            <article class="s4-food-card">
                                ${f.image_url ? `<img src="${escapeHtml(f.image_url)}" alt="${escapeHtml(f.name)}" class="s4-food-thumb" onerror="this.style.display='none'">` : ''}
                                <div class="min-w-0 flex-1">
                                    <div class="text-xs font-bold text-[var(--text-primary)] truncate" title="${escapeHtml(f.name)}">${escapeHtml(f.name)}</div>
                                    ${f.address ? `<div class="text-[11px] text-[var(--text-secondary)] truncate">${escapeHtml(f.address)}</div>` : ''}
                                    <div class="mt-1 flex items-center gap-2 text-[11px] font-mono tabular-nums">
                                        <span class="text-[var(--brand-teal)]">${escapeHtml(f.price_display || 'Chưa rõ giá')}</span>
                                        ${f.rating ? `<span class="text-[var(--text-muted)]">${Number(f.rating).toFixed(1)}/5</span>` : ''}
                                    </div>
                                </div>
                            </article>
                        `).join('')}
                    </div>
                </section>
            ` : ''}

            ${checklistHTML}
        </div>
    `;

    initStep4BudgetSimulator();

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

            const slotType = isObj ? (actItem.slot_type || (isMealStop ? 'meal' : 'attraction')) : 'attraction';
            const isEditableSlot = isObj && actItem.editable !== false && !['transit', 'rest'].includes(slotType);
            const swapBtnHTML = isEditableSlot
                ? `<button type="button" class="s4-swap-btn" data-s4-swap data-day-idx="${safeIdx}" data-stop-idx="${idx}">Đổi điểm</button>`
                : '';

            return `
                <div class="s4-stop-row">
                    <span class="s4-stop-num">${idx + 1}</span>
                    <div class="min-w-0 flex-1">
                        <div class="flex flex-wrap items-center justify-between gap-2">
                            <div class="flex flex-wrap items-center gap-2 text-xs text-[var(--text-secondary)]">
                                ${timeRange ? `<span class="font-semibold text-[var(--text-primary)] font-mono tabular-nums">${escapeHtml(timeRange)}</span>` : ''}
                                <span class="s4-pill">${escapeHtml(catLabel)}</span>
                                ${durationLabel ? `<span class="text-[var(--text-muted)]">${escapeHtml(durationLabel)}</span>` : ''}
                                <span class="s4-pill font-mono tabular-nums ${priceBadgeCls}">${escapeHtml(unifiedPriceText)}</span>
                                ${badgeHTML}
                            </div>
                            ${swapBtnHTML}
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
        panel.querySelectorAll('[data-s4-swap]').forEach((btn) => {
            btn.addEventListener('click', () => {
                openStep4SlotSwap(Number(btn.dataset.dayIdx), Number(btn.dataset.stopIdx), btn);
            });
        });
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

function _haversineKmJs(ptA, ptB) {
    if (!ptA || !ptB) return 0;
    const toRad = (deg) => (deg * Math.PI) / 180;
    const R = 6371;
    const dLat = toRad(ptB[0] - ptA[0]);
    const dLon = toRad(ptB[1] - ptA[1]);
    const a = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(ptA[0])) * Math.cos(toRad(ptB[0])) * Math.sin(dLon / 2) ** 2;
    return 2 * R * Math.asin(Math.min(1, Math.sqrt(a)));
}

function openStep4SlotSwap(dayIdx, stopIdx, triggerEl) {
    const state = window.ViVuPlanner._step4ViewState;
    if (!state || !window.ViVuSlotDrawer) return;
    const dayPlan = state.dailyPlans?.[dayIdx];
    const timeline = Array.isArray(dayPlan?.timeline) && dayPlan.timeline.length ? dayPlan.timeline : (dayPlan?.activities || []);
    const item = timeline[stopIdx];
    if (!item || typeof item !== 'object') return;

    const resolvePt = (st) => {
        if (!st || typeof st !== 'object') return null;
        const pid = String(st.place_id || st.maDiaDiem || '').trim();
        const pname = String(st.activity_name || st.name || '').trim().toLowerCase();
        const lk = state.placeLookup.get(`id:${pid}`) || state.placeLookup.get(`name:${pname}`) || {};
        const lat = Number(st.lat ?? st.latitude ?? st.viDo ?? lk.latitude ?? lk.viDo);
        const lng = Number(st.lng ?? st.longitude ?? st.kinhDo ?? lk.longitude ?? lk.kinhDo);
        return (Number.isFinite(lat) && Number.isFinite(lng) && (lat !== 0 || lng !== 0)) ? [lat, lng] : null;
    };

    const curPt = resolvePt(item);
    const prevPt = stopIdx > 0 ? resolvePt(timeline[stopIdx - 1]) : null;
    const nextPt = stopIdx < timeline.length - 1 ? resolvePt(timeline[stopIdx + 1]) : null;
    const slotType = item.slot_type || 'attraction';
    const baseCtx = item.slot_context || {
        area_name: workflowState.step1Data?.destination || '',
        anchor_coords: curPt,
        prev_stop_coords: prevPt,
        next_stop_coords: nextPt,
        allocated_budget_vnd: Number(item.cost || 0),
        party: {
            adults: Math.max(1, Number(workflowState.step2Data?.travelers || 2) - Number(workflowState.step2Data?.children_count || 0)),
            children: Number(workflowState.step2Data?.children_count || 0),
            has_car: workflowState.step2Data?.preferred_transport === 'personal_car',
        },
        required_traits: Array.isArray(workflowState.step2Data?.interests) ? workflowState.step2Data.interests : [],
    };
    const targets = state.budgetMeta?.sliderTargets || {};
    let targetBudget = Number(baseCtx.allocated_budget_vnd ?? item.cost ?? 0);
    if (slotType === 'hotel_checkin' && Number.isFinite(targets.hotelPerNight)) {
        targetBudget = targets.hotelPerNight;
    } else if ((slotType === 'meal' || slotType === 'cafe') && Number.isFinite(targets.diningPerMeal)) {
        targetBudget = targets.diningPerMeal;
    }
    const ctx = { ...baseCtx, allocated_budget_vnd: targetBudget };

    window.ViVuSlotDrawer.open({
        triggerEl,
        slotId: item.slot_id || `d${dayIdx + 1}_s${stopIdx + 1}`,
        slotType,
        slotLabel: formatVietnameseCategory(slotType),
        currentPlaceId: String(item.place_id || item.maDiaDiem || ''),
        currentName: item.activity_name || item.name || '',
        areaName: ctx.area_name || '',
        slotContext: ctx,
        onSelect: (cand) => {
            const oldCost = Number(item.cost || item.estimated_cost || 0);
            const newCost = cand.cost != null ? Number(cand.cost) : 0;

            item.place_id = String(cand.place_id || '');
            item.activity_name = cand.name || '';
            item.name = cand.name || '';
            item.address = cand.address || '';
            item.cost = newCost;
            item.price_source = cand.price_source || 'unknown';
            item.price_status = cand.price_source === 'unknown' ? 'unknown' : (newCost === 0 ? 'verified_free' : 'paid');
            item.image_url = cand.image_url || '';
            item.is_grounded_db = Boolean(cand.is_grounded_db);
            item.source = cand.source || 'sqlite_db';
            if (cand.lat != null && cand.lng != null) {
                item.lat = Number(cand.lat);
                item.lng = Number(cand.lng);
            }

            if (item.place_id) {
                state.placeLookup.set(`id:${item.place_id}`, {
                    id: item.place_id,
                    name: item.name,
                    latitude: item.lat,
                    longitude: item.lng,
                    category: cand.category || item.category,
                    image_url: item.image_url,
                    price_per_person: newCost,
                    price_status: item.price_status,
                    price_source: item.price_source,
                });
            }

            // Lightweight travel distance/duration recalculation for adjacent stops
            const newPt = (item.lat != null && item.lng != null) ? [Number(item.lat), Number(item.lng)] : null;
            if (newPt && stopIdx > 0 && timeline[stopIdx - 1]?.transport_to_next && prevPt) {
                const d = Number(_haversineKmJs(prevPt, newPt).toFixed(1));
                timeline[stopIdx - 1].transport_to_next.distance_km = d;
                timeline[stopIdx - 1].transport_to_next.duration_mins = Math.max(5, Math.round((d / 30) * 60));
            }
            if (newPt && item.transport_to_next && nextPt) {
                const d = Number(_haversineKmJs(newPt, nextPt).toFixed(1));
                item.transport_to_next.distance_km = d;
                item.transport_to_next.duration_mins = Math.max(5, Math.round((d / 30) * 60));
            }

            // Deterministic budget recalculation
            const bm = state.budgetMeta;
            if (bm) {
                const delta = newCost - oldCost;
                if (slotType === 'meal' || slotType === 'cafe') {
                    bm.diningCost = Math.max(0, bm.diningCost + delta);
                    const el = document.getElementById('s4-budget-dining-val');
                    if (el) el.textContent = formatVndInteger(bm.diningCost);
                } else {
                    bm.activitiesCost = Math.max(0, bm.activitiesCost + delta);
                    const el = document.getElementById('s4-budget-activities-val');
                    if (el) el.textContent = formatVndInteger(bm.activitiesCost);
                }
                bm.totalCost = Math.max(0, bm.totalCost + delta);
                const totalEl = document.getElementById('s4-total-cost-val');
                if (totalEl) totalEl.textContent = formatVndInteger(bm.totalCost);
                if (bm.budgetLimit != null) {
                    const rem = bm.budgetLimit - bm.totalCost;
                    const remLbl = document.getElementById('s4-remaining-label');
                    const remVal = document.getElementById('s4-remaining-val');
                    if (remLbl) remLbl.textContent = rem < 0 ? 'Vượt hạn mức' : 'Còn lại';
                    if (remVal) remVal.textContent = rem >= 0 ? formatVndInteger(rem) : `Vượt ${formatVndInteger(Math.abs(rem))}`;
                }
            }

            selectStep4Day(dayIdx);
        },
    });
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

function renderBudgetDonutSvg(segments) {
    const svg = document.getElementById('s4-budget-donut-svg');
    if (!svg) return;
    const total = segments.reduce((acc, s) => acc + Math.max(0, Number(s.value || 0)), 0);
    const radius = 40;
    const circumference = 2 * Math.PI * radius;
    if (total <= 0) {
        svg.innerHTML = `<circle cx="54" cy="54" r="${radius}" fill="none" stroke="var(--border-subtle)" stroke-width="12"></circle>`;
        return;
    }
    let offset = 0;
    svg.innerHTML = segments
        .filter((s) => Number(s.value || 0) > 0)
        .map((s) => {
            const frac = Number(s.value) / total;
            const len = frac * circumference;
            const dash = `${len.toFixed(2)} ${(circumference - len).toFixed(2)}`;
            const circle = `<circle cx="54" cy="54" r="${radius}" fill="none" stroke="${s.color}" stroke-width="12" stroke-dasharray="${dash}" stroke-dashoffset="${(-offset).toFixed(2)}"></circle>`;
            offset += len;
            return circle;
        })
        .join('');
}

function updateStep4BudgetSimulation() {
    const state = window.ViVuPlanner._step4ViewState;
    const meta = state?.budgetMeta;
    if (!meta) return;

    const accSlider = document.getElementById('s4-slider-accommodation');
    const diningSlider = document.getElementById('s4-slider-dining');
    const transportSlider = document.getElementById('s4-slider-transport');
    const shoppingSlider = document.getElementById('s4-slider-shopping');
    if (!accSlider || !diningSlider || !transportSlider || !shoppingSlider) return;

    const hotelPerNight = Math.max(0, Number(accSlider.value || 0));
    const nights = Math.max(1, Number(meta.nightsCount || 1));
    const accommodation = Math.round(hotelPerNight * nights);
    const dining = Math.max(0, Math.round(Number(diningSlider.value || 0)));
    const transport = Math.max(0, Math.round(Number(transportSlider.value || 0)));
    const shopping = Math.max(0, Math.round(Number(shoppingSlider.value || 0)));
    const activities = Math.max(0, Math.round(Number(meta.activitiesCost || 0)));
    const reserve = Math.max(0, Math.round(Number(meta.reserveCost || 0)));

    meta.accommodationCost = accommodation;
    meta.diningCost = dining;
    meta.transportCost = transport;
    meta.shoppingCost = shopping;
    const total = transport + accommodation + dining + activities + shopping + reserve;
    meta.totalCost = total;

    let mealSlotCount = 0;
    (state.dailyPlans || []).forEach((dp) => {
        const tl = Array.isArray(dp?.timeline) ? dp.timeline : [];
        tl.forEach((it) => {
            if (it && (it.slot_type === 'meal' || it.slot_type === 'cafe')) mealSlotCount += 1;
        });
    });
    const diningPerMeal = Math.round(dining / Math.max(1, mealSlotCount));
    meta.sliderTargets = { hotelPerNight, diningPerMeal };

    (state.dailyPlans || []).forEach((dp) => {
        const tl = Array.isArray(dp?.timeline) ? dp.timeline : [];
        tl.forEach((it) => {
            if (!it || typeof it !== 'object') return;
            it.slot_context = it.slot_context || {};
            if (it.slot_type === 'hotel_checkin') {
                it.slot_context.allocated_budget_vnd = hotelPerNight;
            } else if (it.slot_type === 'meal' || it.slot_type === 'cafe') {
                it.slot_context.allocated_budget_vnd = diningPerMeal;
            }
        });
    });

    const setTxt = (id, txt) => {
        const el = document.getElementById(id);
        if (el) el.textContent = txt;
    };
    setTxt('s4-slider-accommodation-readout', formatVndInteger(hotelPerNight));
    setTxt('s4-slider-dining-readout', formatVndInteger(dining));
    setTxt('s4-slider-transport-readout', formatVndInteger(transport));
    setTxt('s4-slider-shopping-readout', formatVndInteger(shopping));
    setTxt('s4-budget-accommodation-val', formatVndInteger(accommodation));
    setTxt('s4-budget-dining-val', formatVndInteger(dining));
    setTxt('s4-budget-transport-val', formatVndInteger(transport));
    setTxt('s4-budget-shopping-val', formatVndInteger(shopping));
    setTxt('s4-budget-reserve-val', formatVndInteger(reserve));
    setTxt('s4-total-cost-val', formatVndInteger(total));
    setTxt('s4-donut-total', formatVndInteger(total));

    const travelers = Math.max(1, Number(meta.travelersCount || 1));
    setTxt('s4-per-person-val', formatVndInteger(Math.round(total / travelers)));

    const remEl = document.getElementById('s4-remaining-val');
    const remLbl = document.getElementById('s4-remaining-label');
    const limit = Number(meta.budgetLimit || 0);
    if (remEl && remLbl) {
        if (limit <= 0) {
            remLbl.textContent = 'Còn lại';
            remEl.textContent = 'Không giới hạn';
        } else {
            const rem = limit - total;
            remLbl.textContent = rem < 0 ? 'Vượt hạn mức' : 'Còn lại';
            remEl.textContent = rem >= 0 ? formatVndInteger(rem) : `Vượt ${formatVndInteger(Math.abs(rem))}`;
            remEl.className = `s4-kpi-value ${rem < 0 ? 'text-amber-600 dark:text-amber-300' : 'text-[var(--brand-teal)]'}`;
        }
    }

    const segments = [
        { key: 'transport', value: transport, color: '#1B7F79' },
        { key: 'accommodation', value: accommodation, color: '#249E96' },
        { key: 'dining', value: dining, color: '#D4A853' },
        { key: 'activities', value: activities, color: '#64748B' },
        { key: 'shopping', value: shopping, color: '#0EA5E9' },
        { key: 'reserve', value: reserve, color: '#94A3B8' },
    ];
    renderBudgetDonutSvg(segments);

    const bar = document.getElementById('s4-budget-seg-bar');
    if (bar) {
        segments.forEach((s) => {
            const segEl = bar.querySelector(`[data-seg="${s.key}"]`);
            if (segEl) {
                const w = total > 0 ? Math.max(0, Math.round((s.value / total) * 100)) : 0;
                segEl.style.width = `${w}%`;
            }
        });
    }
}

function initStep4BudgetSimulator() {
    ['s4-slider-accommodation', 's4-slider-dining', 's4-slider-transport', 's4-slider-shopping'].forEach((id) => {
        const el = document.getElementById(id);
        if (el) el.addEventListener('input', updateStep4BudgetSimulation);
    });
    updateStep4BudgetSimulation();
}

function applyRelaxedRouteAlternative() {
    const state = window.ViVuPlanner._step4ViewState;
    const alt = state?.data?.plan?.itinerary_json?.comparison_alternative
        || state?.data?.plan?.comparison_alternative;
    if (!alt) return;
    const destInput = document.getElementById('destination-input');
    if (destInput && alt.new_destination) {
        destInput.value = alt.new_destination;
    }
    if (typeof window.ViVuPlanner.setStep1Waypoints === 'function') {
        window.ViVuPlanner.setStep1Waypoints(alt.remaining_waypoints || []);
    }
    if (workflowState.step1Data) {
        workflowState.step1Data.destination = { ...(workflowState.step1Data.destination || {}), name: alt.new_destination || workflowState.step1Data.destination?.name };
        workflowState.step1Data.waypoints = alt.remaining_waypoints || [];
    }
    workflowState.step4Data = null;
    if (typeof loadStep4 === 'function') {
        loadStep4();
    }
}

// =============================================================================
// 4. Namespace & Global Exports
// =============================================================================
Object.assign(window.ViVuPlanner, {
    applyRelaxedRouteAlternative,
    updateStep4BudgetSimulation,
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
window.applyRelaxedRouteAlternative = applyRelaxedRouteAlternative;
