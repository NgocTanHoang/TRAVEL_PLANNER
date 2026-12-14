/**
 * Vi Vu Planner — Thin Bootstrap Coordinator
 * Delegates state, step handlers, SSE streaming, and rendering to planner/*.js
 */
window.ViVuPlanner = window.ViVuPlanner || {};

function initializeWorkflow() {
    setupAutocomplete('origin-input', 'origin-autocomplete', { context: 'departure' });
    setupAutocomplete('destination-input', 'destination-autocomplete', { context: 'destination' });
    if (typeof setupStep1InteractiveMap === 'function') {
        setupStep1InteractiveMap();
    }
    hydrateLandingIntent();

    const locationBtn = document.getElementById('use-current-location-btn');
    if (locationBtn) {
        locationBtn.addEventListener('click', function(e) {
            e.preventDefault();
            handleCurrentLocation();
        });
    }

    const editAddressBtn = document.getElementById('edit-address-btn');
    const confirmAddressBtn = document.getElementById('confirm-address-btn');

    if (editAddressBtn) {
        editAddressBtn.addEventListener('click', function() {
            const chip = document.getElementById('detected-chip');
            const miniMap = document.getElementById('origin-mini-map');
            if (chip) chip.classList.add('hidden');
            if (miniMap) miniMap.classList.add('hidden');
            const originInput = document.getElementById('origin-input');
            if (originInput) {
                originInput.focus();
                originInput.value = '';
            }
            const statusSpan = document.getElementById('location-status');
            if (statusSpan) statusSpan.textContent = '';
        });
    }

    if (confirmAddressBtn) {
        confirmAddressBtn.addEventListener('click', function() {
            const originInput = document.getElementById('origin-input');
            const addressSpan = document.getElementById('detected-address');
            const statusSpan = document.getElementById('location-status');

            if (addressSpan && originInput) {
                const addressText = addressSpan.textContent.split(' • ')[0];
                originInput.value = addressText;
            }

            if (statusSpan) {
                statusSpan.textContent = '✓ Vị trí đã được xác nhận';
                statusSpan.style.color = 'var(--color-accent-dark)';
            }

            const destinationInput = document.getElementById('destination-input');
            if (destinationInput) destinationInput.focus();
        });
    }

    const step1Form = document.getElementById('step1-form');
    if (step1Form) {
        step1Form.addEventListener('submit', handleStep1Submit);
    }

    const step2Form = document.getElementById('step2-form');
    if (step2Form) {
        step2Form.addEventListener('submit', handleStep2Submit);

        const startDateInput = document.getElementById('start-date');
        if (startDateInput && typeof flatpickr === 'function') {
            flatpickr(startDateInput, {
                dateFormat: 'd/m/Y',
                minDate: 'today',
                locale: 'vn',
                defaultDate: null
            });
        }
    }

    const daysInput = document.getElementById('days');
    if (daysInput) {
        const clampDays = function(e) {
            const days = parseInt(this.value, 10);
            if (days < 1) {
                showErrorModal('Số ngày phải lớn hơn 0');
                this.value = 1;
                e.preventDefault();
                e.stopPropagation();
            } else if (days > 14) {
                showErrorModal('Số ngày không được vượt quá 14 ngày');
                this.value = 14;
                e.preventDefault();
                e.stopPropagation();
            }
        };
        daysInput.addEventListener('change', clampDays);
        daysInput.addEventListener('blur', clampDays);
    }

    const travelersInput = document.getElementById('travelers');
    if (travelersInput) {
        const clampTravelers = function(e) {
            const travelers = parseInt(this.value, 10);
            if (travelers < 1) {
                showErrorModal('Số người phải lớn hơn 0');
                this.value = 1;
                e.preventDefault();
                e.stopPropagation();
            } else if (travelers > 20) {
                showErrorModal('Số người không được vượt quá 20 người (tương ứng với 1 gia đình)');
                this.value = 20;
                e.preventDefault();
                e.stopPropagation();
            }
        };
        travelersInput.addEventListener('change', clampTravelers);
        travelersInput.addEventListener('blur', clampTravelers);
    }
}

document.addEventListener('keydown', function(e) {
    if (e.key === 'Escape') {
        closeErrorModal();
    }
});

document.addEventListener('DOMContentLoaded', () => {
    initializeWorkflow();
    loadTravelStyles();

    const step4Header = document.querySelector('#step-4 .step-header h2');
    const step4Intro = document.querySelector('#step-4 .step-header p');
    const step4Notice = document.querySelector('#step-4 .tp-soft');

    if (step4Header) {
        step4Header.textContent = 'Rà soát blueprint chuyến đi trước khi hoàn tất';
    }
    if (step4Intro) {
        step4Intro.textContent = 'Xem lại tổng chi phí, hoạt động gợi ý và timeline từng ngày. Khi bạn bấm tạo lịch trình, Vi Vu sẽ phát tiến độ theo thời gian thực và tự khôi phục nếu trang bị tải lại giữa chừng.';
    }
    if (step4Notice) {
        step4Notice.innerHTML = '<strong class="text-slate-900 dark:text-slate-100">Lưu ý chính xác:</strong> Nút <em>Tạo lịch trình</em> sẽ mở luồng AI theo thời gian thực, phát từng ngày khi sẵn sàng và đồng bộ với trạng thái lưu lịch trình ở backend.';
    }

    resumeTravelPlanStreamFromStorage();
});

window.ViVuPlanner.initializeWorkflow = initializeWorkflow;
window.goToStep = goToStep;
window.selectHotel = selectHotel;
window.createFinalPlan = createFinalPlan;
window.toggleDay = toggleDay;
window.saveCurrentTravelPlan = saveCurrentTravelPlan;
window.closeErrorModal = closeErrorModal;
