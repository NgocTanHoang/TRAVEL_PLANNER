(() => {
    "use strict";

    let currentDays = 7;
    let currentPage = 1;
    let totalPages = 1;

    const statusBanner = document.querySelector("#ai-ops-status-banner");
    const volumeChart = document.querySelector("#ai-ops-volume-chart");
    const distributionBox = document.querySelector("#ai-ops-distribution");
    const logsTbody = document.querySelector("#logs-tbody");
    const logsEmpty = document.querySelector("#logs-empty");
    const logsTableWrap = document.querySelector("#logs-table-wrap");
    const paginationInfo = document.querySelector("#logs-pagination-info");
    const prevBtn = document.querySelector("#logs-prev");
    const nextBtn = document.querySelector("#logs-next");
    const filterForm = document.querySelector("#logs-filter-form");
    const benchmarkBox = document.querySelector("#benchmark-container");

    const traceModal = document.querySelector("#trace-modal");
    const traceSubtitle = document.querySelector("#trace-modal-subtitle");
    const traceBody = document.querySelector("#trace-modal-body");
    const traceClose = document.querySelector("#trace-modal-close");
    const traceFocus = window.vivuPanelFocus && traceModal && traceClose
        ? window.vivuPanelFocus(traceModal, traceClose, null, document.querySelector("#tab-btn-logs"))
        : null;

    function el(tag, text, cls) {
        const node = document.createElement(tag);
        if (text != null) node.textContent = String(text);
        if (cls) node.className = cls;
        return node;
    }

    function svgEl(tag, attrs = {}) {
        const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
        for (const [k, v] of Object.entries(attrs)) {
            node.setAttribute(k, String(v));
        }
        return node;
    }

    function fmtNum(val) {
        return new Intl.NumberFormat("vi-VN").format(val || 0);
    }

    function fmtTime(iso) {
        if (!iso) return "—";
        const d = new Date(iso);
        if (Number.isNaN(d.getTime())) return iso;
        return d.toLocaleString("vi-VN", { hour12: false });
    }

    function statusBadge(status) {
        const cls =
            status === "success"
                ? "ai-ops-status-badge ai-ops-status-success"
                : status === "fallback"
                ? "ai-ops-status-badge ai-ops-status-fallback"
                : "ai-ops-status-badge ai-ops-status-error";
        return el("span", status || "unknown", cls);
    }

    function renderVolumeChart(dailyVolume) {
        volumeChart.replaceChildren();
        if (!Array.isArray(dailyVolume) || dailyVolume.length === 0) {
            volumeChart.append(el("p", "Chưa có dữ liệu lưu lượng.", "text-xs text-[var(--text-secondary)]"));
            return;
        }
        const width = 560;
        const height = 210;
        const padLeft = 36;
        const padBottom = 26;
        const padTop = 12;
        const plotW = width - padLeft - 12;
        const plotH = height - padTop - padBottom;
        const maxTotal = Math.max(1, ...dailyVolume.map((d) => d.total || 0));

        const svg = svgEl("svg", {
            viewBox: `0 0 ${width} ${height}`,
            class: "w-full h-auto",
            role: "img",
            "aria-label": "Biểu đồ lưu lượng yêu cầu AI theo ngày",
        });

        // Horizontal grid lines
        for (let i = 0; i <= 3; i++) {
            const y = padTop + (plotH * i) / 3;
            svg.append(svgEl("line", {
                x1: padLeft,
                y1: y,
                x2: width - 12,
                y2: y,
                stroke: "var(--border-subtle)",
                "stroke-dasharray": "3 3",
            }));
            const val = Math.round(maxTotal * (1 - i / 3));
            const lbl = svgEl("text", {
                x: padLeft - 6,
                y: y + 4,
                "text-anchor": "end",
                fill: "var(--text-secondary)",
                "font-size": "10",
            });
            lbl.textContent = String(val);
            svg.append(lbl);
        }

        const n = dailyVolume.length;
        const slotW = plotW / n;
        const barW = Math.max(6, Math.min(28, slotW * 0.62));

        dailyVolume.forEach((d, idx) => {
            const x = padLeft + idx * slotW + (slotW - barW) / 2;
            const sH = ((d.success || 0) / maxTotal) * plotH;
            const fH = ((d.fallback || 0) / maxTotal) * plotH;
            const eH = ((d.error || 0) / maxTotal) * plotH;

            let yCursor = padTop + plotH;
            if (sH > 0) {
                yCursor -= sH;
                svg.append(svgEl("rect", { x, y: yCursor, width: barW, height: sH, rx: 2, fill: "var(--brand-teal)" }));
            }
            if (fH > 0) {
                yCursor -= fH;
                svg.append(svgEl("rect", { x, y: yCursor, width: barW, height: fH, rx: 2, fill: "var(--accent-gold)" }));
            }
            if (eH > 0) {
                yCursor -= eH;
                svg.append(svgEl("rect", { x, y: yCursor, width: barW, height: eH, rx: 2, fill: "var(--status-error)" }));
            }

            if (n <= 10 || idx % Math.ceil(n / 7) === 0 || idx === n - 1) {
                const xl = svgEl("text", {
                    x: x + barW / 2,
                    y: height - 8,
                    "text-anchor": "middle",
                    fill: "var(--text-secondary)",
                    "font-size": "10",
                });
                xl.textContent = (d.date || "").slice(5);
                svg.append(xl);
            }
        });

        volumeChart.append(svg);
    }

    function renderDistribution(data) {
        distributionBox.replaceChildren();
        const byMod = data.error_distribution?.by_module || [];
        const byErr = data.error_distribution?.by_error_type || [];
        const byModel = data.model_breakdown || [];

        const modWrap = el("div", null, "space-y-2");
        modWrap.append(el("h3", "Theo Module", "text-xs font-bold uppercase tracking-wider text-[var(--text-secondary)]"));
        if (!byMod.length) {
            modWrap.append(el("p", "Chưa có dữ liệu module.", "text-xs text-[var(--text-secondary)]"));
        } else {
            const maxModTotal = Math.max(...byMod.map((m) => m.total || 0), 1);
            for (const m of byMod) {
                const row = el("div", null, "rounded-[6px] bg-[var(--bg-elevated)] px-3 py-2 text-xs space-y-1.5");
                const top = el("div", null, "flex items-center justify-between gap-2");
                top.append(
                    el("span", m.module, "font-semibold text-[var(--text-primary)]"),
                    el(
                        "span",
                        `${m.total} tổng · ${m.success} OK · ${m.fallback} fallback · ${m.error} lỗi`,
                        "font-mono tabular-nums text-[var(--text-secondary)]"
                    )
                );
                const track = el("div", null, "h-1.5 w-full rounded-[4px] bg-[var(--border-subtle)] overflow-hidden flex");
                const okPct = ((m.success || 0) / maxModTotal) * 100;
                const fbPct = ((m.fallback || 0) / maxModTotal) * 100;
                const errPct = ((m.error || 0) / maxModTotal) * 100;
                if (okPct > 0) {
                    const seg = el("div", null, "h-full bg-[var(--brand-teal)]");
                    seg.style.width = `${okPct.toFixed(1)}%`;
                    track.append(seg);
                }
                if (fbPct > 0) {
                    const seg = el("div", null, "h-full bg-[var(--accent-gold)]");
                    seg.style.width = `${fbPct.toFixed(1)}%`;
                    track.append(seg);
                }
                if (errPct > 0) {
                    const seg = el("div", null, "h-full bg-[var(--status-error)]");
                    seg.style.width = `${errPct.toFixed(1)}%`;
                    track.append(seg);
                }
                row.append(top, track);
                modWrap.append(row);
            }
        }
        distributionBox.append(modWrap);

        const modelWrap = el("div", null, "space-y-2");
        modelWrap.append(el("h3", "Theo Model", "text-xs font-bold uppercase tracking-wider text-[var(--text-secondary)]"));
        if (!byModel.length) {
            modelWrap.append(el("p", "Chưa có dữ liệu model.", "text-xs text-[var(--text-secondary)]"));
        } else {
            const topModels = byModel.slice(0, 5);
            const maxReq = Math.max(...topModels.map((item) => item.requests || 0), 1);
            for (const item of topModels) {
                const row = el("div", null, "rounded-[6px] bg-[var(--bg-elevated)] px-3 py-2 text-xs space-y-1.5");
                const top = el("div", null, "flex items-center justify-between gap-2");
                top.append(
                    el("span", `${item.model_name} (${item.provider})`, "font-semibold text-[var(--text-primary)]"),
                    el(
                        "span",
                        `${item.requests} lượt · ${item.avg_latency_ms.toFixed(1)} ms · $${item.estimated_cost_usd.toFixed(4)}`,
                        "font-mono tabular-nums text-[var(--text-secondary)]"
                    )
                );
                const track = el("div", null, "h-1.5 w-full rounded-[4px] bg-[var(--border-subtle)] overflow-hidden");
                const bar = el("div", null, "h-full rounded-[4px] bg-[#64748B]");
                bar.style.width = `${(((item.requests || 0) / maxReq) * 100).toFixed(1)}%`;
                track.append(bar);
                row.append(top, track);
                modelWrap.append(row);
            }
        }
        distributionBox.append(modelWrap);

        if (byErr.length) {
            const errWrap = el("div", null, "space-y-2");
            errWrap.append(el("h3", "Loại lỗi ghi nhận", "text-xs font-bold uppercase tracking-wider text-[var(--status-error)]"));
            const maxErr = Math.max(...byErr.map((e) => e.count || 0), 1);
            for (const e of byErr) {
                const row = el("div", null, "rounded-[6px] bg-[var(--status-error-soft)] px-3 py-2 text-xs text-[var(--status-error)] space-y-1.5");
                const top = el("div", null, "flex items-center justify-between gap-2");
                top.append(el("span", e.error_type, "font-semibold"), el("span", String(e.count), "font-mono tabular-nums font-bold"));
                const track = el("div", null, "h-1.5 w-full rounded-[4px] bg-black/10 overflow-hidden");
                const bar = el("div", null, "h-full rounded-[4px] bg-[var(--status-error)]");
                bar.style.width = `${(((e.count || 0) / maxErr) * 100).toFixed(1)}%`;
                track.append(bar);
                row.append(top, track);
                errWrap.append(row);
            }
            distributionBox.append(errWrap);
        }
    }

    async function loadSummary() {
        const resp = await fetch(`/api/admin/ai-ops/summary/?days=${currentDays}`);
        if (!resp.ok) throw new Error(`Summary HTTP ${resp.status}`);
        const d = await resp.json();

        document.querySelector("#kpi-total-requests").textContent = fmtNum(d.total_requests);
        document.querySelector("#kpi-grounding-sub").textContent =
            d.avg_poi_grounding_rate == null ? "Grounding: N/A" : `Grounding: ${d.avg_poi_grounding_rate.toFixed(1)}%`;
        document.querySelector("#kpi-success-rate").textContent = `${d.task_success_rate.toFixed(1)}%`;
        document.querySelector("#kpi-fallback-sub").textContent = `Fallback: ${d.fallback_rate.toFixed(1)}%`;
        document.querySelector("#kpi-p95-latency").textContent = `${d.p95_latency_ms.toFixed(1)} ms`;
        document.querySelector("#kpi-p50-sub").textContent = `P50: ${d.p50_latency_ms.toFixed(1)} ms`;
        document.querySelector("#kpi-cost-usd").textContent = `$${d.total_estimated_cost_usd.toFixed(4)}`;
        document.querySelector("#kpi-tokens-sub").textContent = `Tokens: ${fmtNum(d.total_tokens)}`;
        document.querySelector("#kpi-tool-rate").textContent = `${d.tool_success_rate.toFixed(1)}%`;
        document.querySelector("#kpi-tool-sub").textContent = `${fmtNum(d.tool_success_total)} / ${fmtNum(d.tool_calls_total)} calls`;
        document.querySelector("#kpi-error-rate").textContent = `${d.error_rate.toFixed(1)}%`;

        renderVolumeChart(d.daily_volume || []);
        renderDistribution(d);
    }

    function openTraceModal(item, trigger) {
        traceSubtitle.textContent = `#${item.id} · ${item.module} · ${item.endpoint || item.operation_name} · ${fmtTime(item.created_at)}`;
        traceBody.replaceChildren();

        const metaGrid = el("div", null, "grid grid-cols-2 gap-3 text-xs");
        const pairs = [
            ["Provider / Model", `${item.provider} / ${item.model_name || "—"}`],
            ["Retrieval Mode", item.retrieval_mode],
            ["Latency", `${Number(item.latency_ms || 0).toFixed(2)} ms`],
            ["Tokens / Cost", `${fmtNum(item.total_tokens)} tok · $${Number(item.estimated_cost_usd || 0).toFixed(6)}`],
            ["Tool Calls", `${item.tool_success_count} / ${item.tool_calls_count}`],
            ["POI Grounding", item.poi_grounding_rate == null ? "N/A" : `${(item.poi_grounding_rate * 100).toFixed(1)}%`],
        ];
        for (const [k, v] of pairs) {
            const card = el("div", null, "rounded-[6px] bg-[var(--bg-elevated)] p-2.5");
            card.append(el("p", k, "text-[var(--text-secondary)]"), el("p", v, "font-mono font-semibold text-[var(--text-primary)] mt-0.5"));
            metaGrid.append(card);
        }
        traceBody.append(metaGrid);

        if (item.error_type || item.error_message) {
            const errBox = el("div", null, "rounded-[6px] bg-[var(--status-error-soft)] p-3 text-xs text-[var(--status-error)] space-y-1");
            errBox.append(
                el("p", `Error: ${item.error_type || "Error"}`, "font-bold"),
                el("pre", item.error_message || "", "whitespace-pre-wrap font-mono")
            );
            traceBody.append(errBox);
        }

        traceBody.append(el("p", "Trace Metadata", "text-xs font-bold uppercase tracking-wider text-[var(--text-secondary)]"));
        const pre = el(
            "pre",
            JSON.stringify(item.trace_metadata || {}, null, 2),
            "rounded-[6px] bg-[var(--bg-elevated)] border border-[var(--border-subtle)] p-3 text-xs font-mono overflow-x-auto text-[var(--text-primary)]"
        );
        traceBody.append(pre);

        if (traceFocus) {
            traceFocus.open(trigger);
        } else {
            traceModal.hidden = false;
            traceClose.focus();
        }
    }

    function closeTraceModal() {
        if (traceFocus) {
            traceFocus.close();
        } else {
            traceModal.hidden = true;
        }
    }

    async function loadLogs() {
        const params = new URLSearchParams(new FormData(filterForm));
        params.set("days", String(currentDays));
        params.set("page", String(currentPage));
        params.set("page_size", "20");

        const resp = await fetch(`/api/admin/ai-ops/logs/?${params.toString()}`);
        if (!resp.ok) throw new Error(`Logs HTTP ${resp.status}`);
        const d = await resp.json();

        totalPages = Math.max(1, d.total_pages || 1);
        currentPage = d.page || 1;
        paginationInfo.textContent = `Trang ${currentPage} / ${totalPages} (${fmtNum(d.count)} bản ghi)`;
        prevBtn.disabled = currentPage <= 1;
        nextBtn.disabled = currentPage >= totalPages;

        logsTbody.replaceChildren();
        const rows = d.results || [];
        logsEmpty.hidden = rows.length > 0;
        logsTableWrap.hidden = rows.length === 0;

        for (const item of rows) {
            const tr = el("tr", null, "cursor-pointer");
            tr.tabIndex = 0;
            tr.addEventListener("click", () => openTraceModal(item, tr));
            tr.addEventListener("keydown", (e) => {
                if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    openTraceModal(item, tr);
                }
            });

            tr.append(
                el("td", fmtTime(item.created_at), "py-3 px-3 font-mono text-xs text-[var(--text-secondary)] whitespace-nowrap"),
                el("td", item.module, "py-3 px-3 font-semibold text-xs text-[var(--text-primary)]"),
                el("td", item.model_name || item.provider, "py-3 px-3 font-mono text-xs text-[var(--text-primary)]"),
                el("td", item.retrieval_mode, "py-3 px-3 font-mono text-xs text-[var(--text-secondary)]"),
                el("td", `${Number(item.latency_ms || 0).toFixed(1)} ms`, "py-3 px-3 font-mono tabular-nums text-xs text-right"),
                el("td", `${fmtNum(item.total_tokens)} · $${Number(item.estimated_cost_usd || 0).toFixed(4)}`, "py-3 px-3 font-mono tabular-nums text-xs text-right")
            );
            const tdStatus = el("td", null, "py-3 px-3");
            tdStatus.append(statusBadge(item.status));
            tr.append(tdStatus);
            logsTbody.append(tr);
        }
    }

    async function loadBenchmark() {
        const resp = await fetch("/api/admin/ai-ops/benchmark/");
        if (!resp.ok) throw new Error(`Benchmark HTTP ${resp.status}`);
        const d = await resp.json();
        benchmarkBox.replaceChildren();

        if (!d.available) {
            const empty = el("div", null, "rounded-[8px] border border-dashed border-[var(--border-subtle)] p-6 space-y-2 text-sm");
            empty.append(
                el("p", d.message || "Chưa có dữ liệu benchmark.", "text-[var(--text-secondary)]"),
                el("code", d.cli_command || "python vivu_backend/manage.py run_ai_eval", "block rounded-[6px] bg-[var(--bg-elevated)] p-3 font-mono text-xs text-[var(--text-primary)]")
            );
            benchmarkBox.append(empty);
            return;
        }

        const snap = d.environment_snapshot || {};
        const ds = d.dataset || {};
        const header = el("div", null, "flex flex-wrap items-center justify-between gap-2 text-xs text-[var(--text-secondary)]");
        header.append(
            el("span", `Cập nhật lúc: ${fmtTime(d.generated_at || d.file_mtime)} · ${ds.total_queries || 0} queries · ${snap.active_pois || 0} active POIs · ${snap.chroma_embeddings || 0} embeddings`),
            el("code", d.cli_command, "rounded-[6px] bg-[var(--bg-elevated)] px-2.5 py-1 font-mono text-[var(--text-primary)]")
        );
        benchmarkBox.append(header);

        const benchTabs = el("div", null, "flex flex-wrap items-center gap-2 border-b border-[var(--border-subtle)] pb-2");
        benchTabs.setAttribute("role", "tablist");
        const retrievalTab = el("button", "Đánh giá truy hồi (Retrieval)", "ai-ops-tab px-3.5 py-2 text-xs font-semibold rounded-[6px]");
        retrievalTab.type = "button";
        retrievalTab.id = "bench-tab-retrieval";
        retrievalTab.setAttribute("role", "tab");
        retrievalTab.setAttribute("aria-selected", "true");
        retrievalTab.setAttribute("aria-controls", "bench-panel-retrieval");

        const routeTab = el("button", "Tối ưu tuyến đường (2-opt)", "ai-ops-tab px-3.5 py-2 text-xs font-semibold rounded-[6px]");
        routeTab.type = "button";
        routeTab.id = "bench-tab-route";
        routeTab.setAttribute("role", "tab");
        routeTab.setAttribute("aria-selected", "false");
        routeTab.setAttribute("aria-controls", "bench-panel-route");
        benchTabs.append(retrievalTab, routeTab);
        benchmarkBox.append(benchTabs);

        const retrievalPanel = el("div", null, "space-y-4 pt-2");
        retrievalPanel.id = "bench-panel-retrieval";
        retrievalPanel.setAttribute("role", "tabpanel");
        retrievalPanel.setAttribute("aria-labelledby", "bench-tab-retrieval");

        const routePanel = el("div", null, "space-y-4 pt-2");
        routePanel.id = "bench-panel-route";
        routePanel.setAttribute("role", "tabpanel");
        routePanel.setAttribute("aria-labelledby", "bench-tab-route");
        routePanel.hidden = true;

        retrievalTab.addEventListener("click", () => {
            retrievalTab.setAttribute("aria-selected", "true");
            routeTab.setAttribute("aria-selected", "false");
            retrievalPanel.hidden = false;
            routePanel.hidden = true;
        });
        routeTab.addEventListener("click", () => {
            routeTab.setAttribute("aria-selected", "true");
            retrievalTab.setAttribute("aria-selected", "false");
            routePanel.hidden = false;
            retrievalPanel.hidden = true;
        });

        const wrap = el("div", null, "overflow-x-auto");
        const table = el("table", null, "ai-ops-table w-full text-left text-sm");
        const thead = el("thead");
        const hrow = el("tr");
        for (const h of ["Experiment", "Recall@5", "Recall@10", "Precision@5", "MRR", "nDCG@10", "ID Valid", "P50 (ms)", "P95 (ms)"]) {
            hrow.append(el("th", h, "py-3 px-3"));
        }
        thead.append(hrow);
        table.append(thead);

        const tbody = el("tbody");
        for (const exp of d.experiments || []) {
            const o = exp.overall || {};
            const isBest = exp.key && exp.key === d.best_experiment_key;
            const tr = el("tr", null, isBest ? "bg-[var(--brand-teal-soft)]" : "");
            const labelTd = el("td", null, "py-3 px-3 font-semibold text-xs text-[var(--text-primary)]");
            labelTd.append(el("span", exp.label));
            if (isBest) {
                labelTd.append(el("span", "Best", "ml-2 rounded-[4px] bg-[var(--brand-teal)] text-[var(--on-brand-teal)] px-2 py-0.5 text-[10px] font-bold"));
            }
            tr.append(
                labelTd,
                el("td", Number(o.recall_at_5 || 0).toFixed(4), "py-3 px-3 font-mono tabular-nums text-xs"),
                el("td", Number(o.recall_at_10 || 0).toFixed(4), "py-3 px-3 font-mono tabular-nums text-xs"),
                el("td", Number(o.precision_at_5 || 0).toFixed(4), "py-3 px-3 font-mono tabular-nums text-xs"),
                el("td", Number(o.mrr || 0).toFixed(4), "py-3 px-3 font-mono tabular-nums text-xs"),
                el("td", Number(o.ndcg_at_10 || 0).toFixed(4), "py-3 px-3 font-mono tabular-nums text-xs font-bold"),
                el("td", `${Number(o.id_validity_rate_pct || 0).toFixed(2)}%`, "py-3 px-3 font-mono tabular-nums text-xs"),
                el("td", Number(o.p50_latency_ms || 0).toFixed(2), "py-3 px-3 font-mono tabular-nums text-xs"),
                el("td", Number(o.p95_latency_ms || 0).toFixed(2), "py-3 px-3 font-mono tabular-nums text-xs")
            );
            tbody.append(tr);
        }
        table.append(tbody);
        wrap.append(table);
        retrievalPanel.append(wrap);

        const cases = d.hardest_cases || [];
        if (cases.length) {
            retrievalPanel.append(el("h3", "Top Failure / Hardest Cases", "text-xs font-bold uppercase tracking-wider text-[var(--text-secondary)] pt-2"));
            const list = el("div", null, "space-y-2");
            for (const c of cases) {
                const item = el("div", null, "rounded-[6px] bg-[var(--bg-elevated)] p-3 text-xs space-y-1");
                item.append(
                    el("p", `${c.id} [${c.category}]: ${c.query}`, "font-semibold text-[var(--text-primary)]"),
                    el("p", c.analysis, "text-[var(--text-secondary)]")
                );
                list.append(item);
            }
            retrievalPanel.append(list);
        }

        const ro = d.route_optimization;
        if (ro && ro.sample_itineraries) {
            routePanel.append(el("h3", "Tối ưu hóa tuyến đường (KNN Clustering + 2-opt TSP)", "text-xs font-bold uppercase tracking-wider text-[var(--brand-teal)]"));
            const roCard = el("div", null, "rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-4 grid grid-cols-1 sm:grid-cols-4 gap-3 text-xs");
            const stats = [
                ["Quãng đường TB / ngày (Trước)", `${Number(ro.unoptimized_avg_daily_distance_km || 0).toFixed(2)} km`],
                ["Quãng đường TB / ngày (Sau)", `${Number(ro.optimized_avg_daily_distance_km || 0).toFixed(2)} km`],
                ["Mức giảm quãng đường", `${Number(ro.distance_reduction_pct || 0).toFixed(2)}%`],
                ["Thời gian tối ưu TB", `${Number(ro.avg_optimization_ms || 0).toFixed(2)} ms (${ro.sample_itineraries} mẫu)`],
            ];
            for (const [k, v] of stats) {
                const cell = el("div");
                cell.append(
                    el("p", k, "text-[var(--text-secondary)]"),
                    el("p", v, "font-mono tabular-nums text-sm font-bold text-[var(--text-primary)] mt-1")
                );
                roCard.append(cell);
            }
            routePanel.append(roCard);
        } else {
            routePanel.append(el("p", "Chưa có dữ liệu benchmark tối ưu tuyến đường.", "text-xs text-[var(--text-secondary)]"));
        }

        benchmarkBox.append(retrievalPanel, routePanel);
    }

    async function refreshAll() {
        statusBanner.textContent = "Đang tải dữ liệu AI Ops…";
        try {
            await Promise.all([loadSummary(), loadLogs(), loadBenchmark()]);
            statusBanner.textContent = `Đã cập nhật dữ liệu (${currentDays} ngày gần nhất).`;
        } catch (err) {
            statusBanner.textContent = `Không tải được dữ liệu: ${err.message}`;
        }
    }

    document.querySelectorAll("[data-days]").forEach((btn) => {
        btn.addEventListener("click", () => {
            currentDays = Number(btn.dataset.days || 7);
            currentPage = 1;
            document.querySelectorAll("[data-days]").forEach((b) => {
                b.setAttribute("aria-pressed", b === btn ? "true" : "false");
            });
            refreshAll();
        });
    });

    document.querySelector("#ai-ops-refresh")?.addEventListener("click", refreshAll);

    filterForm?.addEventListener("submit", (e) => {
        e.preventDefault();
        currentPage = 1;
        loadLogs();
    });

    prevBtn?.addEventListener("click", () => {
        if (currentPage > 1) {
            currentPage -= 1;
            loadLogs();
        }
    });
    nextBtn?.addEventListener("click", () => {
        if (currentPage < totalPages) {
            currentPage += 1;
            loadLogs();
        }
    });

    const tabLogsBtn = document.querySelector("#tab-btn-logs");
    const tabBenchBtn = document.querySelector("#tab-btn-benchmark");
    const tabLogsPanel = document.querySelector("#tab-panel-logs");
    const tabBenchPanel = document.querySelector("#tab-panel-benchmark");

    tabLogsBtn?.addEventListener("click", () => {
        tabLogsBtn.setAttribute("aria-selected", "true");
        tabBenchBtn.setAttribute("aria-selected", "false");
        tabLogsPanel.hidden = false;
        tabBenchPanel.hidden = true;
    });

    tabBenchBtn?.addEventListener("click", () => {
        tabBenchBtn.setAttribute("aria-selected", "true");
        tabLogsBtn.setAttribute("aria-selected", "false");
        tabBenchPanel.hidden = false;
        tabLogsPanel.hidden = true;
    });

    traceClose?.addEventListener("click", closeTraceModal);
    traceModal?.addEventListener("click", (e) => {
        if (e.target === traceModal) closeTraceModal();
    });
    document.addEventListener("keydown", (e) => {
        if (e.key === "Escape" && traceModal && !traceModal.hidden) {
            closeTraceModal();
        }
    });

    refreshAll();
})();
