    (() => {
        let lastWeatherLookupKey = "";
        let refreshFrame = null;
        let lastRenderedStyleSignature = "";
        let lastObservedStep = null;

        const assistantContent = {
            1: {
                title: "Sẵn sàng dẫn đường",
                message: "Tôi sẽ kiểm tra khoảng cách, tuyến đường và khả năng di chuyển giữa hai địa điểm.",
                status: "Vi Vu đang chờ thông tin điểm đi và điểm đến."
            },
            2: {
                title: "Cá nhân hóa hành trình",
                message: "Tôi sẽ cá nhân hóa lịch trình theo thời gian, số người và phong cách du lịch của bạn.",
                status: "Vi Vu đang chuẩn bị cấu hình nhịp điệu cho chuyến đi."
            },
            3: {
                title: "Phân tích ngân sách",
                message: "Tôi đang ước tính ngân sách và lọc khách sạn phù hợp với chuyến đi.",
                status: "Vi Vu đang so sánh chi phí di chuyển, lưu trú và hoạt động."
            },
            4: {
                title: "Rà soát lịch trình",
                message: "Hãy kiểm tra lại kế hoạch trước khi tạo lịch trình cuối cùng.",
                status: "Vi Vu đã tổng hợp các mảnh ghép chính của chuyến đi."
            }
        };

        const styleDescriptions = {
            budget: "Ưu tiên ngân sách hợp lý và trải nghiệm tiết kiệm.",
            standard: "Cân bằng giữa chi phí, sự thoải mái và trải nghiệm.",
            luxury: "Tập trung vào tiện nghi cao cấp và dịch vụ tốt.",
            adventure: "Thiên về khám phá, di chuyển năng động và trải nghiệm mới.",
            cultural: "Ưu tiên chiều sâu văn hóa, di sản và câu chuyện địa phương.",
            gastronomy: "Đặt ẩm thực làm trọng tâm của chuyến đi.",
            eco: "Ưu tiên trải nghiệm bền vững, gần thiên nhiên.",
            wellness: "Nhịp điệu thư giãn, chăm sóc sức khỏe và cân bằng.",
            family: "Tối ưu cho nhóm gia đình và nhu cầu đa thế hệ.",
            romantic: "Không gian riêng tư, giàu cảm xúc và nhẹ nhàng.",
            slow: "Lịch trình thong thả, ít vội vàng.",
            digital_nomad: "Phù hợp kết hợp làm việc và trải nghiệm.",
            photography: "Ưu tiên điểm chụp đẹp và thời gian ánh sáng tốt."
        };

        const styleIcons = {
            budget: "TK",
            standard: "TC",
            luxury: "CC",
            adventure: "KP",
            cultural: "VH",
            gastronomy: "AT",
            eco: "ST",
            wellness: "TG",
            family: "GD",
            romantic: "LM",
            slow: "TD",
            digital_nomad: "DN",
            shop_leisure: "MS",
            photography: "NA",
            religious: "TL",
            festival: "LH",
            extreme: "MM"
        };

        function safeText(id, value) {
            const el = document.getElementById(id);
            if (el) el.textContent = value;
        }

        function selectedOptionLabel(select) {
            if (!select || !select.options || select.selectedIndex < 0) return "";
            const option = select.options[select.selectedIndex];
            return option ? option.textContent.replace(/^.+?\s/, "").trim() : "";
        }

        function setWeatherVisual({
            expanded = false,
            location = "Điểm đến chưa được xác nhận",
            status = "Chờ dữ liệu",
            temp = "--°C",
            summary = "Thời tiết sẽ hiện sau khi Vi Vu xác nhận điểm đến và lấy tọa độ thật.",
            feelsLike = "--°C",
            humidity = "--%",
            iconUrl = ""
        } = {}) {
            safeText("weather-location", location);
            safeText("weather-temp", temp);
            safeText("weather-summary", summary);
            safeText("weather-feels-like", feelsLike);
            safeText("weather-humidity", humidity);
            safeText("weather-status-badge", status);

            const card = document.getElementById("weather-preview-card");
            if (card) {
                card.hidden = !expanded;
            }
            const previewBar = document.getElementById("step1-preview-bar");
            if (previewBar) {
                previewBar.classList.toggle("is-expanded", Boolean(expanded));
            }

            const shell = document.getElementById("weather-icon-shell");
            if (!shell) return;

            if (iconUrl) {
                shell.classList.remove("is-empty");
                shell.innerHTML = `<img src="${iconUrl}" alt="Biểu tượng thời tiết">`;
            } else {
                shell.classList.add("is-empty");
                shell.innerHTML = '<svg class="h-4 w-4" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9Z"/></svg>';
            }
        }

        function getDestinationGeo() {
            if (typeof workflowState !== "undefined" && workflowState?.step1Data?.destination) {
                const destination = workflowState.step1Data.destination;
                const lat = destination.latitude ?? destination.lat ?? destination.viDo;
                const lon = destination.longitude ?? destination.lon ?? destination.lng ?? destination.kinhDo;
                if (lat !== undefined && lon !== undefined && lat !== null && lon !== null) {
                    return {
                        name: destination.name || destination.display_name || document.getElementById("destination-input")?.value || "Điểm đến",
                        lat: Number(lat),
                        lon: Number(lon)
                    };
                }
            }
            const destInput = document.getElementById("destination-input");
            const rawLat = destInput?.dataset?.lat;
            const rawLon = destInput?.dataset?.lon;
            if (rawLat !== undefined && rawLat !== "" && rawLon !== undefined && rawLon !== "") {
                const lat = Number(rawLat);
                const lon = Number(rawLon);
                if (Number.isFinite(lat) && Number.isFinite(lon)) {
                    return {
                        name: destInput.value.trim() || "Điểm đến",
                        lat,
                        lon
                    };
                }
            }
            return null;
        }

        async function syncWeatherCard() {
            const destinationGeo = getDestinationGeo();
            if (!destinationGeo || Number.isNaN(destinationGeo.lat) || Number.isNaN(destinationGeo.lon)) {
                lastWeatherLookupKey = "";
                setWeatherVisual({ expanded: false });
                return;
            }

            const lookupKey = `${destinationGeo.name}:${destinationGeo.lat.toFixed(4)}:${destinationGeo.lon.toFixed(4)}`;
            if (lookupKey === lastWeatherLookupKey) return;
            lastWeatherLookupKey = lookupKey;

            setWeatherVisual({
                expanded: true,
                location: destinationGeo.name,
                status: "Đang tải",
                summary: "Vi Vu đang lấy thời tiết hiện tại cho điểm đến này."
            });

            try {
                const url = `/api/v1/weather/?lat=${destinationGeo.lat}&lon=${destinationGeo.lon}`;
                const response = await fetch(url);
                if (!response.ok) throw new Error(`OpenWeather ${response.status}`);
                const data = await response.json();
                const weather = Array.isArray(data.weather) && data.weather.length ? data.weather[0] : {};
                const main = data.main || {};
                const description = weather.description
                    ? weather.description.charAt(0).toUpperCase() + weather.description.slice(1)
                    : "Không có mô tả thời tiết.";

                setWeatherVisual({
                    expanded: true,
                    location: destinationGeo.name,
                    status: "Đã cập nhật",
                    temp: Number.isFinite(main.temp) ? `${Math.round(main.temp)}°C` : "--°C",
                    summary: description,
                    feelsLike: Number.isFinite(main.feels_like) ? `${Math.round(main.feels_like)}°C` : "--°C",
                    humidity: Number.isFinite(main.humidity) ? `${Math.round(main.humidity)}%` : "--%",
                    iconUrl: weather.icon ? `https://openweathermap.org/img/wn/${weather.icon}@2x.png` : ""
                });
            } catch (error) {
                console.error("OpenWeather error:", error);
                setWeatherVisual({
                    expanded: true,
                    location: destinationGeo.name,
                    status: "Không khả dụng",
                    summary: "Chưa thể tải thời tiết lúc này. Bạn vẫn có thể tiếp tục lập lịch trình."
                });
            }
        }

        function refreshAssistantAndSummary() {
            const currentStep = document.querySelector(".step-content.active")?.id?.split("-")[1] || "1";
            const payload = assistantContent[Number(currentStep)] || assistantContent[1];
            safeText("Vi Vu-title", payload.title);
            safeText("Vi Vu-message", payload.message);
            safeText("Vi Vu-status", payload.status);

            const progressBar = document.getElementById("workflow-progress-bar");
            if (progressBar) progressBar.style.width = `${Math.max(25, Math.min(100, Number(currentStep) * 25))}%`;

            const origin = (document.getElementById("origin-input")?.value || "").trim();
            const destination = (document.getElementById("destination-input")?.value || "").trim();
            const startDate = (document.getElementById("start-date")?.value || "").trim();
            const days = (document.getElementById("days")?.value || "3").trim();
            const travelers = (document.getElementById("travelers")?.value || "2").trim();
            const styleSelect = document.getElementById("travel-style");
            const styleLabel = selectedOptionLabel(styleSelect) || "Tiêu chuẩn";

            safeText("summary-route", origin && destination ? `${origin} → ${destination}` : "Chưa xác định điểm đi và điểm đến");
            safeText("summary-schedule", startDate ? `${startDate} • ${days} ngày` : "Chưa chọn ngày đi");
            safeText("summary-travelers", `${travelers} người • ${days} ngày`);
            safeText("summary-style", styleLabel);
            safeText("travel-style-display", styleLabel);
            safeText("stitch-preview-route", origin && destination ? `${origin} → ${destination}` : "Đang chờ nhập điểm đến...");

            document.querySelectorAll(".step-item").forEach((item) => {
                const step = Number(item.dataset.step || 0);
                item.removeAttribute("aria-current");
                if (step === Number(currentStep)) item.setAttribute("aria-current", "step");
            });

            syncWeatherCard();
        }

        function rerenderTravelStyleCards() {
            const select = document.getElementById("travel-style");
            const container = document.getElementById("travel-style-cards");
            if (!select || !container) return;
            const options = Array.from(select.options).filter((option) => !option.disabled && option.value);
            const signature = `${select.value}|${options.map((option) => `${option.value}:${option.textContent}`).join("|")}`;
            if (!options.length) {
                if (container.innerHTML) container.innerHTML = "";
                lastRenderedStyleSignature = "";
                return;
            }
            if (signature === lastRenderedStyleSignature) return;
            lastRenderedStyleSignature = signature;

            container.innerHTML = options.map((option) => {
                const value = option.value;
                const label = option.textContent.replace(/^[^\s]+\s/, "").trim() || option.textContent.trim();
                const selected = select.value === value;
                return `
                    <button type="button" class="travel-style-card ${selected ? "is-selected" : ""}" data-style-value="${value}" aria-pressed="${selected ? "true" : "false"}">
                        <span class="travel-style-icon font-mono text-xs font-bold">${styleIcons[value] || "VV"}</span>
                        <span>
                            <strong class="block text-sm text-[var(--text-primary)]">${label}</strong>
                            <span class="mt-1 block text-sm leading-6 theme-text-muted">${styleDescriptions[value] || "Phong cách du lịch được tải động từ hệ thống."}</span>
                        </span>
                    </button>
                `;
            }).join("");

            container.querySelectorAll(".travel-style-card").forEach((card) => {
                card.addEventListener("click", () => {
                    if (select.value === card.dataset.styleValue) return;
                    select.value = card.dataset.styleValue;
                    select.dispatchEvent(new Event("change", { bubbles: true }));
                    scheduleRefresh();
                });
            });
        }

        function syncButtonAria(button) {
            if (!button) return;
            button.setAttribute("aria-disabled", button.disabled ? "true" : "false");
        }

        function scheduleRefresh() {
            if (refreshFrame !== null) return;
            refreshFrame = window.requestAnimationFrame(() => {
                refreshFrame = null;
                refreshAssistantAndSummary();
                rerenderTravelStyleCards();
                syncButtonAria(document.getElementById("step3-continue"));
                syncButtonAria(document.getElementById("step4-create"));
            });
        }

        function installStepObserver() {
            const stepNodes = document.querySelectorAll(".step-content");
            if (!stepNodes.length) return;

            const observer = new MutationObserver(() => {
                const currentStep = document.querySelector(".step-content.active")?.id || "";
                if (currentStep === lastObservedStep) return;
                lastObservedStep = currentStep;
                scheduleRefresh();
            });

            stepNodes.forEach((node) => {
                observer.observe(node, { attributes: true, attributeFilter: ["class"] });
            });

            lastObservedStep = document.querySelector(".step-content.active")?.id || "";
        }

        document.addEventListener("DOMContentLoaded", () => {
            scheduleRefresh();

            ["origin-input", "destination-input", "start-date", "days", "travelers", "travel-style"].forEach((id) => {
                const element = document.getElementById(id);
                if (!element) return;
                ["input", "change", "blur"].forEach((eventName) => {
                    element.addEventListener(eventName, scheduleRefresh);
                });
            });

            installStepObserver();
            window.addEventListener("vivu:destination-hydrated", scheduleRefresh);

            const styleSelect = document.getElementById("travel-style");
            if (styleSelect) {
                styleSelect.addEventListener("travel-styles:loaded", scheduleRefresh);
                window.setTimeout(scheduleRefresh, 300);
                window.setTimeout(scheduleRefresh, 900);
            }

            syncButtonAria(document.getElementById("step3-continue"));
            syncButtonAria(document.getElementById("step4-create"));

            document.querySelectorAll(".step2-stepper-btn").forEach((btn) => {
                btn.addEventListener("click", () => {
                    const target = document.getElementById(btn.dataset.stepTarget || "");
                    if (!target) return;
                    const min = Number(target.min || 1);
                    const max = Number(target.max || 99);
                    const nextVal = Math.min(max, Math.max(min, (Number(target.value) || min) + Number(btn.dataset.stepDelta || 0)));
                    target.value = String(nextVal);
                    target.dispatchEvent(new Event("change", { bubbles: true }));
                    scheduleRefresh();
                });
            });

            document.querySelectorAll(".step2-pace-pill").forEach((pill) => {
                pill.addEventListener("click", () => {
                    document.querySelectorAll(".step2-pace-pill").forEach((p) => p.classList.remove("is-selected"));
                    pill.classList.add("is-selected");
                });
            });

            const customBudget = document.getElementById("custom-budget-input");
            document.querySelectorAll(".step3-budget-preset").forEach((preset) => {
                preset.addEventListener("click", () => {
                    document.querySelectorAll(".step3-budget-preset").forEach((p) => p.classList.remove("is-selected"));
                    preset.classList.add("is-selected");
                    if (customBudget && preset.dataset.budgetVnd) {
                        customBudget.value = preset.dataset.budgetVnd;
                    }
                });
            });
        });
    })();
