/**
 * Controlador de la página de KPIs del Área.
 * Consulta la API independiente /api/kpis y renderiza los indicadores de
 * confiabilidad (MTTR y Hora Hombre) sin alterar el dashboard principal.
 */

const state = { data: null, breakdownData: null, apsBreakdownRange: null, breakdownRefreshError: false, kpisRequest: 0, breakdownRequest: 0, dailyRequest: 0, dailyLoading: false, excludedRequest: 0, kpisLoading: false, breakdownLoading: false, sapExportVersion: null, sapExportChecking: false, sapOffendersData: null, sapOffendersRequest: 0, selectedSapMachines: null, selectedSapEquipment: null, selectedBreakdownMachines: null, selectedBreakdownStations: null, breakdownCross: null };
let systemComparison = null;

const elements = {
    breakdownStart: document.querySelector("#breakdownStart"),
    breakdownEnd: document.querySelector("#breakdownEnd"),
    sapDailyStart: document.querySelector("#sapDailyStart"),
    sapDailyEnd: document.querySelector("#sapDailyEnd"),
    sapDailyChart: document.querySelector("#sapDailyChart"),
    mttrStart: document.querySelector("#mttrStart"),
    mttrEnd: document.querySelector("#mttrEnd"),
    sapBreakdownPeriod: document.querySelector("#sapBreakdownPeriod"),
    sapBreakdownMinutes: document.querySelector("#sapBreakdownMinutes"),
    sapBreakdownPercent: document.querySelector("#sapBreakdownPercent"),
    sapBreakdownBasis: document.querySelector("#sapBreakdownBasis"),
    sapBreakdownCoverage: document.querySelector("#sapBreakdownCoverage"),
    sapBreakdownExcludedButton: document.querySelector("#sapBreakdownExcludedButton"),
    sapExcludedDialog: document.querySelector("#sapExcludedDialog"),
    sapExcludedClose: document.querySelector("#sapExcludedClose"),
    sapExcludedCloseBottom: document.querySelector("#sapExcludedCloseBottom"),
    sapExcludedPeriod: document.querySelector("#sapExcludedPeriod"),
    sapExcludedContent: document.querySelector("#sapExcludedContent"),
    apsBreakdownPeriod: document.querySelector("#apsBreakdownPeriod"),
    apsBreakdownMinutes: document.querySelector("#apsBreakdownMinutes"),
    apsBreakdownPercent: document.querySelector("#apsBreakdownPercent"),
    apsBreakdownStatus: document.querySelector("#apsBreakdownStatus"),
    sapBreakdownMachines: document.querySelector("#sapBreakdownMachines"),
    sapBreakdownStations: document.querySelector("#sapBreakdownStations"),
    sapBreakdownMachineCaption: document.querySelector("#sapBreakdownMachineCaption"),
    sapBreakdownStationCaption: document.querySelector("#sapBreakdownStationCaption"),
    sapBreakdownOtherStations: document.querySelector("#sapBreakdownOtherStations"),
    breakdownMachineFilter: document.querySelector("#breakdownMachineFilter"),
    breakdownMachineSummary: document.querySelector("#breakdownMachineSummary"),
    breakdownMachineOptions: document.querySelector("#breakdownMachineOptions"),
    breakdownMachineAll: document.querySelector("#breakdownMachineAll"),
    breakdownMachineNone: document.querySelector("#breakdownMachineNone"),
    breakdownStationFilter: document.querySelector("#breakdownStationFilter"),
    breakdownStationSummary: document.querySelector("#breakdownStationSummary"),
    breakdownStationOptions: document.querySelector("#breakdownStationOptions"),
    breakdownStationAll: document.querySelector("#breakdownStationAll"),
    breakdownStationNone: document.querySelector("#breakdownStationNone"),
    mttrTotal: document.querySelector("#mttrTotal"),
    effortTotal: document.querySelector("#effortTotal"),
    apsLostMinutes: document.querySelector("#apsLostMinutes"),
    sapDowntimeTotal: document.querySelector("#sapDowntimeTotal"),
    mttrRows: document.querySelector("#mttrRows"),
    mttrEmpty: document.querySelector("#mttrEmpty"),
    monthlyMttrTitle: document.querySelector("#monthlyMttrTitle"),
    monthlyMttrBest: document.querySelector("#monthlyMttrBest"),
    monthlyMttrChart: document.querySelector("#monthlyMttrChart"),
    monthlyMttrDetail: document.querySelector("#monthlyMttrDetail") || createMttrDetail(),
    monthlyHourManTitle: document.querySelector("#monthlyHourManTitle"),
    monthlyHourManBest: document.querySelector("#monthlyHourManBest"),
    monthlyHourManChart: document.querySelector("#monthlyHourManChart"),
    sapOffendersTitle: document.querySelector("#sapOffendersTitle"),
    sapOffendersCoverage: document.querySelector("#sapOffendersCoverage"),
    sapOffendersTotal: document.querySelector("#sapOffendersTotal"),
    sapOffendersElectrical: document.querySelector("#sapOffendersElectrical"),
    sapOffendersMechanical: document.querySelector("#sapOffendersMechanical"),
    sapOffendersOther: document.querySelector("#sapOffendersOther"),
    sapOffendersOtherGroup: document.querySelector("#sapOffendersOtherGroup"),
    sapOffendersDonut: document.querySelector("#sapOffendersDonut"),
    sapOffendersDonutTotal: document.querySelector("#sapOffendersDonutTotal"),
    sapOffendersChart: document.querySelector("#sapOffendersChart"),
    sapOffendersDetail: document.querySelector("#sapOffendersDetail"),
    sapOffendersStart: document.querySelector("#sapOffendersStart"),
    sapOffendersEnd: document.querySelector("#sapOffendersEnd"),
    syncSapOffenders: document.querySelector("#syncSapOffenders"),
    sapEquipmentFilter: document.querySelector("#sapEquipmentFilter"),
    sapEquipmentSummary: document.querySelector("#sapEquipmentSummary"),
    sapEquipmentSearch: document.querySelector("#sapEquipmentSearch"),
    sapEquipmentOptions: document.querySelector("#sapEquipmentOptions"),
    sapEquipmentAll: document.querySelector("#sapEquipmentAll"),
    sapEquipmentNone: document.querySelector("#sapEquipmentNone"),
    sapMachinesTitle: document.querySelector("#sapMachinesTitle"),
    sapMachinesUnassigned: document.querySelector("#sapMachinesUnassigned"),
    sapMachinesFilter: document.querySelector("#sapMachinesFilter"),
    sapMachinesSummary: document.querySelector("#sapMachinesSummary"),
    sapMachinesOptions: document.querySelector("#sapMachinesOptions"),
    sapMachinesAll: document.querySelector("#sapMachinesAll"),
    sapMachinesNone: document.querySelector("#sapMachinesNone"),
    sapMachinesChart: document.querySelector("#sapMachinesChart"),
    sapMachinesDetail: document.querySelector("#sapMachinesDetail"),
    toast: document.querySelector("#toast"),
};

function createMttrDetail() {
    const detail = document.createElement("div");
    detail.id = "monthlyMttrDetail";
    detail.className = "sap-offenders-detail";
    detail.setAttribute("aria-live", "polite");
    document.querySelector("#monthlyMttrChart").after(detail);
    return detail;
}

const breakdownFilters = {
    machines: { selection: "selectedBreakdownMachines", filter: elements.breakdownMachineFilter, summary: elements.breakdownMachineSummary, options: elements.breakdownMachineOptions, all: elements.breakdownMachineAll, none: elements.breakdownMachineNone, chart: elements.sapBreakdownMachines, label: "máquinas", singular: "máquina" },
    stations: { selection: "selectedBreakdownStations", filter: elements.breakdownStationFilter, summary: elements.breakdownStationSummary, options: elements.breakdownStationOptions, all: elements.breakdownStationAll, none: elements.breakdownStationNone, chart: elements.sapBreakdownStations, label: "estaciones", singular: "estación" },
};

document.addEventListener("DOMContentLoaded", () => {
    window.lucide?.createIcons();
    initializeDateRange(elements.breakdownStart, elements.breakdownEnd, () => loadBreakdown());
    initializeDateRange(elements.sapDailyStart, elements.sapDailyEnd, () => loadSapDailyBreakdown());
    initializeDateRange(elements.mttrStart, elements.mttrEnd, loadKpis);
    initializeDateRange(elements.sapOffendersStart, elements.sapOffendersEnd, loadSapOffenders);
    setupSystemComparison();
    bindEvents();
    loadBreakdown();
    loadSapDailyBreakdown();
    loadKpis();
    loadSapOffenders();
    loadSystemComparison();
    setInterval(() => {
        refreshKpis();
    }, 60000);
    document.addEventListener("visibilitychange", () => {
        refreshKpis();
    });
});

function localIsoDate() {
    const now = new Date();
    const offset = now.getTimezoneOffset();
    return new Date(now.getTime() - offset * 60000).toISOString().slice(0, 10);
}

function refreshKpis() {
    if (document.visibilityState !== "visible") return;
    if (!state.breakdownLoading) loadBreakdown({ background: true });
    if (!state.dailyLoading) loadSapDailyBreakdown();
    if (!state.kpisLoading && !state.sapExportChecking) checkSapExport();
}

async function checkSapExport() {
    state.sapExportChecking = true;
    try {
        const response = await fetch("/api/kpis/sap-version", { cache: "no-store" });
        const payload = await response.json();
        if (!response.ok || !Number.isSafeInteger(payload.version) || payload.version < 0) {
            throw new Error(payload.error || "No fue posible verificar la exportación SAP.");
        }
        if (!state.kpisLoading && (state.sapExportVersion === null || payload.version > state.sapExportVersion)) {
            await Promise.all([loadKpis(), ...(systemComparison ? [loadSystemComparison()] : [])]);
        }
    } catch (error) {
        showToast(error.message, true);
    } finally {
        state.sapExportChecking = false;
    }
}

function initializeDateRange(start, end, onChange) {
    const today = localIsoDate();
    [[start, `${today.slice(0, 7)}-01`], [end, today]].forEach(([input, initialDate]) => {
        if (window.flatpickr) {
            window.flatpickr(input, { altInput: true, altFormat: "d/m/y", dateFormat: "Y-m-d", defaultDate: initialDate, maxDate: today, allowInput: false, onChange });
        } else {
            input.type = "date";
            input.value = initialDate;
            input.max = today;
            input.addEventListener("change", onChange);
        }
    });
}

function bindEvents() {
    elements.syncSapOffenders.addEventListener("click", syncSapOffenders);
    elements.sapBreakdownExcludedButton.addEventListener("click", showSapExcludedOrders);
    elements.sapExcludedClose.addEventListener("click", () => elements.sapExcludedDialog.close());
    elements.sapExcludedCloseBottom.addEventListener("click", () => elements.sapExcludedDialog.close());
    elements.sapExcludedDialog.addEventListener("close", () => { state.excludedRequest += 1; });
    Object.keys(breakdownFilters).forEach(bindBreakdownFilter);
    Object.entries(breakdownFilters).forEach(([kind, filter]) => {
        filter.chart.addEventListener("click", event => {
            const button = event.target.closest("button[data-key]");
            if (!button || !filter.chart.contains(button)) return;
            selectBreakdownCross(kind, button.dataset.key);
            const replacement = [...filter.chart.querySelectorAll("button[data-key]")].find(item => item.dataset.key === button.dataset.key);
            replacement?.focus({ preventScroll: true });
        });
    });
    elements.sapEquipmentSearch.addEventListener("input", renderSapEquipmentOptions);
    elements.sapEquipmentOptions.addEventListener("change", event => {
        if (!event.target.matches('input[type="checkbox"]')) return;
        if (state.selectedSapEquipment === null) state.selectedSapEquipment = new Set(groupSapOffendersByEquipment(state.sapOffendersData?.sap_offenders || []).map(item => item.equipment));
        if (event.target.checked) state.selectedSapEquipment.add(event.target.value);
        else state.selectedSapEquipment.delete(event.target.value);
        updateSapEquipmentSummary();
        renderSapOffenderChart();
    });
    elements.sapEquipmentAll.addEventListener("click", () => selectSapEquipment(true));
    elements.sapEquipmentNone.addEventListener("click", () => selectSapEquipment(false));
    elements.sapMachinesOptions.addEventListener("change", event => {
        if (!event.target.matches('input[type="checkbox"]')) return;
        if (event.target.checked) state.selectedSapMachines.add(event.target.value);
        else state.selectedSapMachines.delete(event.target.value);
        updateSapMachineSummary();
        renderSapMachines();
    });
    elements.sapMachinesAll.addEventListener("click", () => selectSapMachines(true));
    elements.sapMachinesNone.addEventListener("click", () => selectSapMachines(false));
    document.addEventListener("keydown", event => {
        if (event.key === "Escape") {
            if (elements.sapExcludedDialog.open) {
                event.preventDefault();
                elements.sapExcludedDialog.close();
                return;
            }
            closeSapOffenderDetail();
            elements.sapMachinesFilter.open = false;
            elements.sapEquipmentFilter.open = false;
            Object.values(breakdownFilters).forEach(filter => { filter.filter.open = false; });
        }
    });
    document.addEventListener("click", event => {
        if (!elements.sapOffendersDetail.contains(event.target) && !elements.sapMachinesDetail.contains(event.target)
            && !event.target.closest(".sap-offender-bar, .sap-machine-bar")) closeSapOffenderDetail();
        if (!elements.sapMachinesFilter.contains(event.target)) elements.sapMachinesFilter.open = false;
        if (!elements.sapEquipmentFilter.contains(event.target)) elements.sapEquipmentFilter.open = false;
        Object.values(breakdownFilters).forEach(filter => {
            if (!filter.filter.contains(event.target)) filter.filter.open = false;
        });
    });
}

function selectedRange(startInput, endInput) {
    const start = startInput.value;
    const end = endInput.value;
    if (!start || !end || start > end || end > localIsoDate()) throw new Error("Seleccione un período válido, sin fechas futuras.");
    return { start_date: start, end_date: end };
}

function formatNumber(value) {
    return Number(value || 0).toLocaleString("es-CL", { maximumFractionDigits: 0 });
}

function formatSapMinutes(value) {
    return Number(value || 0).toLocaleString("es-CL", { maximumFractionDigits: 0 });
}

async function loadSapDailyBreakdown() {
    const requestId = ++state.dailyRequest;
    state.dailyLoading = true;
    try {
        const query = new URLSearchParams(selectedRange(elements.sapDailyStart, elements.sapDailyEnd));
        elements.sapDailyChart.textContent = "Cargando Breakdown diario SAP...";
        const response = await fetch(`/api/kpis/sap-daily-breakdown?${query}`, { cache: "no-store" });
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.error || "No fue posible cargar el Breakdown diario SAP.");
        if (requestId === state.dailyRequest) renderSapDailyBreakdown(payload);
    } catch (error) {
        if (requestId === state.dailyRequest) elements.sapDailyChart.textContent = error.message;
    } finally {
        if (requestId === state.dailyRequest) state.dailyLoading = false;
    }
}

function renderSapDailyBreakdown(data) {
    const days = data.days;
    if (!data.machine_count || !Array.isArray(days) || !days.length ||
        days.some(day => day.percent !== null && (!Number.isFinite(day.percent) || day.percent < 0))) {
        throw new Error("No hay una base válida para calcular el Breakdown diario SAP.");
    }
    const width = Math.max(700, days.length * 70 + 75);
    const height = 260;
    const left = 60, right = 25, top = 25, bottom = 45;
    const maximum = Math.max(...days.map(day => day.percent ?? 0), 1);
    const x = index => left + (index + 0.5) * (width - left - right) / days.length;
    const y = value => top + (height - top - bottom) * (1 - value / maximum);
    const grid = [0, .25, .5, .75, 1].map(ratio => {
        const position = y(maximum * ratio);
        return `<line x1="${left}" y1="${position}" x2="${width - right}" y2="${position}" class="xy-grid"/><text x="${left - 8}" y="${position + 4}" class="xy-y-label">${formatBreakdownPercent(maximum * ratio)}</text>`;
    }).join("");
    const lines = days.slice(1).map((day, index) => {
        const previous = days[index];
        if (previous.percent === null || day.percent === null) return "";
        return `<line x1="${x(index)}" y1="${y(previous.percent)}" x2="${x(index + 1)}" y2="${y(day.percent)}" class="monthly-breakdown-line"/>`;
    }).join("");
    const markers = days.map((day, index) => {
        const value = day.percent === null ? "N/D" : `${formatBreakdownPercent(day.percent)} · ${formatSapMinutes(day.minutes)} min`;
        const [year, month, date] = day.date.split("-");
        const detail = `${date}/${month}/${year} · ${value} · ${day.available} de ${day.orders} avisos verificables · ${day.unallocated || 0} sin asignar · ${day.excluded || 0} fuera del catálogo · ${day.midnight || 0} con inicio 00:00`;
        const point = day.percent === null
            ? `<text x="${x(index)}" y="${height - bottom - 8}" text-anchor="middle" class="xy-x-label">N/D</text>`
            : `<circle class="daily-point" cx="${x(index)}" cy="${y(day.percent)}" r="5"/>`;
        return `<g tabindex="0" role="img" aria-label="${escapeHtml(detail)}"><title>${escapeHtml(detail)}</title>${point}</g><text x="${x(index)}" y="${height - bottom + 20}" text-anchor="middle" class="xy-x-label">${escapeHtml(`${date}/${month}`)}</text>`;
    }).join("");
    const unallocated = days.reduce((total, day) => total + (day.unallocated || 0), 0);
    const midnight = days.reduce((total, day) => total + (day.midnight || 0), 0);
    const coverage = `Avisos sin asignar por fecha de aviso: ${formatNumber(unallocated)} · Asignaciones con inicio 00:00 para revisión: ${formatNumber(midnight)}. Pase el cursor por cada punto para ver su cobertura.`;
    elements.sapDailyChart.innerHTML = `<p class="sap-breakdown-caption">${escapeHtml(coverage)}</p><svg width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="group" aria-label="Breakdown diario SAP, fechas en el eje horizontal y porcentaje en el eje vertical"><text x="${left}" y="14" class="xy-axis-title">Breakdown SAP (%)</text>${grid}${lines}${markers}<text x="${width - right}" y="${height - 5}" text-anchor="end" class="xy-axis-title">Fecha operativa</text></svg>`;
}

function formatSapOffenderName(item) {
    if (!item.station) return item.equipment;
    const station = item.station.toLocaleLowerCase("es-CL")
        .replace(/^[\p{L}]/u, character => character.toLocaleUpperCase("es-CL"))
        .replace(/\b(?:plc|hmi|sap|aps|oee|[a-z]{1,4}\d+)\b/gi, code => code.toUpperCase());
    return /^\d{6}$/.test(item.equipment) ? `${station} (${item.equipment})` : station;
}

function renderSapOrderCircumstance(order) {
    const text = String(order.circumstance || order.detail || "").trim();
    if (!text) return `<span class="table-secondary">Sin detalle SAP</span>`;
    const preview = text.length > 90 ? `${text.slice(0, 90)}…` : text;
    return `<details class="failure-detail"><summary>${escapeHtml(preview)}<span>Ver detalle completo</span></summary><p>${escapeHtml(text)}</p></details>`;
}

function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, char => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[char]));
}

function showToast(message, error = false) {
    elements.toast.textContent = message;
    elements.toast.className = `toast show${error ? " error" : ""}`;
    clearTimeout(showToast.timer);
    showToast.timer = setTimeout(() => { elements.toast.className = "toast"; }, 3200);
}

async function loadKpis() {
    const requestId = ++state.kpisRequest;
    state.kpisLoading = true;
    clearMttr("Cargando datos del período...");
    try {
        const query = new URLSearchParams(selectedRange(elements.mttrStart, elements.mttrEnd));
        const response = await fetch(`/api/kpis?${query}`, { cache: "no-store" });
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.error || "No fue posible cargar los KPIs.");
        if (requestId !== state.kpisRequest) return;
        state.data = payload;
        if (Number.isSafeInteger(payload.sap_export_version)) state.sapExportVersion = payload.sap_export_version;
        renderMetrics();
        renderMttr();
        renderMttrRankings();
        renderHourManRankings();
    } catch (error) {
        if (requestId === state.kpisRequest) {
            clearMttr("No fue posible cargar los datos del período.");
            showToast(error.message, true);
        }
    } finally {
        if (requestId === state.kpisRequest) {
            state.kpisLoading = false;
        }
    }
}

function clearMttr(message) {
    state.data = null;
    [elements.mttrTotal, elements.effortTotal, elements.apsLostMinutes, elements.sapDowntimeTotal].forEach(element => { element.textContent = "N/D"; });
    elements.mttrRows.innerHTML = "";
    elements.mttrEmpty.hidden = false;
    elements.mttrEmpty.querySelector("p").textContent = message;
    elements.monthlyMttrTitle.textContent = "Ranking del período";
    elements.monthlyHourManTitle.textContent = "Valor del período";
    [elements.monthlyMttrBest, elements.monthlyHourManBest].forEach(element => { element.textContent = "Sin datos"; });
    [elements.monthlyMttrChart, elements.monthlyHourManChart].forEach(element => { element.textContent = message; });
    elements.monthlyMttrDetail.textContent = "";
}

function clearBreakdown(message) {
    state.breakdownData = null;
    state.breakdownRefreshError = false;
    elements.sapBreakdownPeriod.textContent = "Acumulado del período";
    elements.sapBreakdownPercent.textContent = "N/D";
    elements.sapBreakdownMinutes.textContent = "Sin datos";
    elements.sapBreakdownBasis.textContent = message;
    elements.sapBreakdownCoverage.textContent = "";
    elements.sapBreakdownExcludedButton.hidden = true;
    elements.sapBreakdownMachines.textContent = message;
    elements.sapBreakdownStations.textContent = message;
    elements.sapBreakdownOtherStations.textContent = "";
    elements.sapBreakdownMachineCaption.textContent = "Cargando datos SAP...";
    elements.sapBreakdownStationCaption.textContent = "Cargando datos SAP...";
    Object.values(breakdownFilters).forEach(filter => { filter.filter.hidden = true; });
}

async function loadBreakdown({ background = false } = {}) {
    const requestId = ++state.breakdownRequest;
    state.breakdownLoading = true;
    let apsRequest;
    let preserve = false;
    const previousData = state.breakdownData;
    try {
        const range = selectedRange(elements.breakdownStart, elements.breakdownEnd);
        preserve = Boolean(background && previousData && previousData.start_date === range.start_date && previousData.end_date === range.end_date);
        const preserveAps = Boolean(background && state.apsBreakdownRange?.start_date === range.start_date && state.apsBreakdownRange?.end_date === range.end_date);
        if (!preserve) clearBreakdown("Cargando Breakdown SAP...");
        if (!preserveAps) clearApsBreakdown("Cargando datos APS...");
        const query = new URLSearchParams(range);
        apsRequest = loadApsBreakdown(query, requestId, preserveAps);
        const response = await fetch(`/api/kpis/sap-breakdown?${query}`, { cache: "no-store" });
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.error || "No fue posible cargar el Breakdown SAP.");
        if (requestId !== state.breakdownRequest) return;
        if (!preserve || JSON.stringify(payload) !== JSON.stringify(previousData)) {
            const machineScroll = elements.sapBreakdownMachines.scrollTop;
            const stationScroll = elements.sapBreakdownStations.scrollTop;
            const active = document.activeElement;
            const activeChart = [elements.sapBreakdownMachines, elements.sapBreakdownStations].find(chart => chart.contains(active));
            const activeKey = active?.classList?.contains("sap-breakdown-button") ? active.dataset.key : null;
            state.breakdownData = payload;
            renderSapBreakdown();
            if (preserve) {
                elements.sapBreakdownMachines.scrollTop = machineScroll;
                elements.sapBreakdownStations.scrollTop = stationScroll;
                if (activeChart && activeKey !== null) {
                    [...activeChart.querySelectorAll(".sap-breakdown-button")].find(button => button.dataset.key === activeKey)?.focus({ preventScroll: true });
                }
            }
        } else if (state.breakdownRefreshError) {
            const coverage = previousData.sap_offenders_coverage;
            elements.sapBreakdownCoverage.textContent = coverage ? `Detalle SAP: ${coverage.available} de ${coverage.total} órdenes.` : "";
        }
        state.breakdownRefreshError = false;
    } catch (error) {
        if (requestId === state.breakdownRequest) {
            if (preserve) {
                state.breakdownData = previousData;
                state.breakdownRefreshError = true;
                elements.sapBreakdownCoverage.textContent = "No fue posible actualizar SAP; se muestra el último resultado.";
            } else {
                clearBreakdown("No fue posible cargar el Breakdown SAP.");
                if (!apsRequest) clearApsBreakdown("No fue posible consultar el período APS.");
                showToast(error.message, true);
            }
        }
    } finally {
        if (apsRequest) await apsRequest;
        if (requestId === state.breakdownRequest) state.breakdownLoading = false;
    }
}

function clearApsBreakdown(message) {
    state.apsBreakdownRange = null;
    elements.apsBreakdownPeriod.textContent = "Acumulado del período";
    elements.apsBreakdownPercent.textContent = "N/D";
    elements.apsBreakdownMinutes.textContent = "Sin datos";
    elements.apsBreakdownStatus.textContent = message;
}

async function loadApsBreakdown(query, requestId, preserve = false) {
    try {
        const response = await fetch(`/api/kpis/aps-breakdown?${query}`, { cache: "no-store" });
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.error || "No fue posible cargar APS.");
        if (!Number.isFinite(payload.percent) || payload.percent < 0 || !Number.isFinite(payload.minutes) || payload.minutes < 0) {
            throw new Error("APS entregó valores inválidos.");
        }
        if (requestId !== state.breakdownRequest) return;
        let status = "Consulta directa APS para el rango seleccionado.";
        if (payload.source === "sqlite" || payload.source === "aps_guardado") {
            const timestamp = new Date(`${payload.updated_at.replace(" ", "T")}Z`);
            status = `Guardado en SQLite · actualizado ${timestamp.toLocaleString("es-CL")}${payload.source === "aps_guardado" ? " · primera consulta a APS" : ""}.`;
        }
        elements.apsBreakdownPeriod.textContent = `Acumulado · ${formatDateRange(payload.start_date, payload.end_date)}`;
        elements.apsBreakdownMinutes.textContent = `${formatSapMinutes(payload.minutes)} min`;
        elements.apsBreakdownPercent.textContent = formatBreakdownPercent(payload.percent);
        if (elements.apsBreakdownStatus.textContent !== status) elements.apsBreakdownStatus.textContent = status;
        state.apsBreakdownRange = { start_date: payload.start_date, end_date: payload.end_date };
    } catch (error) {
        if (requestId === state.breakdownRequest) {
            if (preserve) elements.apsBreakdownStatus.textContent = `No fue posible actualizar APS; se muestra el último resultado. ${error.message}`;
            else clearApsBreakdown(error.message);
        }
    }
}

function sapBreakdownStation(value) {
    return String(value || "").split(" - ")[0].trim();
}

function sapBreakdownStationKey(value) {
    return value.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toUpperCase();
}

function calculateSapBreakdown(data) {
    const machines = [...new Set(data.sap_machines || [])];
    const start = Date.parse(`${data.start_date}T00:00:00Z`);
    const end = Date.parse(`${data.end_date}T00:00:00Z`);
    const days = (end - start) / 86400000 + 1;
    if (!machines.length || !Number.isInteger(days) || days < 1) return null;
    const machineMinutes = new Map(machines.map(machine => [machine, 0]));
    const machineStations = new Map(machines.map(machine => [machine, new Map()]));
    const stations = new Map();
    for (const value of data.sap_stations || []) {
        const name = sapBreakdownStation(value);
        if (name) stations.set(sapBreakdownStationKey(name), { name, minutes: 0 });
    }
    let unassignedMachineMinutes = 0;
    let unclassifiedStationMinutes = 0;
    for (const offender of data.sap_offenders || []) {
        const minutes = Number(offender.minutes);
        if (!Number.isFinite(minutes) || minutes < 0) throw new Error("Los minutos de parada SAP no son válidos.");
        if (!machineMinutes.has(offender.machine)) {
            unassignedMachineMinutes += minutes;
            continue;
        }
        machineMinutes.set(offender.machine, machineMinutes.get(offender.machine) + minutes);
        const station = sapBreakdownStation(offender.station);
        const machineGroups = machineStations.get(offender.machine);
        if (station) {
            const key = sapBreakdownStationKey(station);
            if (!stations.has(key)) stations.set(key, { name: station, minutes: 0 });
            stations.get(key).minutes += minutes;
            if (!machineGroups.has(key)) machineGroups.set(key, { name: stations.get(key).name, minutes: 0 });
            machineGroups.get(key).minutes += minutes;
        } else {
            unclassifiedStationMinutes += minutes;
            if (!machineGroups.has("")) machineGroups.set("", { name: "Sin identificar", minutes: 0 });
            machineGroups.get("").minutes += minutes;
        }
    }
    if (unclassifiedStationMinutes > 0) {
        stations.set("", { name: "Sin identificar", minutes: unclassifiedStationMinutes });
    }
    const machineBasis = days * 24 * 60;
    const areaBasis = machineBasis * machines.length;
    const minutes = [...machineMinutes.values()].reduce((sum, value) => sum + value, 0);
    return {
        days, machineBasis, areaBasis, minutes, unassignedMachineMinutes, unclassifiedStationMinutes,
        percent: minutes * 100 / areaBasis,
        machines: [...machineMinutes].map(([name, value]) => ({
            name, minutes: value, percent: value * 100 / machineBasis,
            stations: [...machineStations.get(name)].filter(([, station]) => station.minutes > 0).map(([key, station]) => ({
                key,
                name: formatSapOffenderName({ station: station.name, equipment: "" }),
                minutes: station.minutes, percent: station.minutes * 100 / machineBasis,
            })).sort((a, b) => b.minutes - a.minutes || a.name.localeCompare(b.name, "es")),
        }))
            .sort((a, b) => b.minutes - a.minutes || a.name.localeCompare(b.name)),
        stations: [...stations].map(([key, station]) => ({
            key,
            name: formatSapOffenderName({ station: station.name, equipment: "" }),
            minutes: station.minutes,
            percent: station.minutes * 100 / areaBasis,
        })).sort((a, b) => b.minutes - a.minutes || a.name.localeCompare(b.name, "es")),
    };
}

function formatBreakdownPercent(value) {
    return `${Number(value).toLocaleString("es-CL", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} %`;
}

function renderSapBreakdownRows(container, rows, kind, emptyMessage) {
    if (!rows.length) {
        container.innerHTML = `<div class="chart-empty">${escapeHtml(emptyMessage)}</div>`;
        return;
    }
    const maximum = Math.max(...rows.map(row => row.percent), 0);
    container.innerHTML = rows.map(row => {
        const key = kind === "machines" ? row.name : row.key;
        const pressed = state.breakdownCross?.kind === kind && state.breakdownCross.key === key;
        return `
        <button type="button" class="breakdown-row sap-breakdown-row sap-breakdown-button" data-key="${escapeHtml(key)}" aria-pressed="${pressed}" title="${escapeHtml(`${row.name} · ${formatSapMinutes(row.minutes)} min de parada confirmada`)}">
            <span>${escapeHtml(row.name)}</span><span class="breakdown-track"><span style="width:${maximum ? row.percent / maximum * 100 : 0}%"></span></span>
            <strong>${formatBreakdownPercent(row.percent)}</strong>
        </button>`;
    }).join("");
}

function selectBreakdownCross(kind, key) {
    const active = state.breakdownCross;
    state.breakdownCross = active?.kind === kind && active.key === key ? null : { kind, key };
    const result = state.breakdownData && calculateSapBreakdown(state.breakdownData);
    if (result) renderBreakdownCharts(result);
}

function resetBreakdownCross() {
    if (!state.breakdownCross) return;
    state.breakdownCross = null;
    const result = state.breakdownData && calculateSapBreakdown(state.breakdownData);
    if (result) renderBreakdownCharts(result);
}

function bindBreakdownFilter(kind) {
    const filter = breakdownFilters[kind];
    filter.filter.addEventListener("toggle", () => {
        if (filter.filter.open) resetBreakdownCross();
    });
    filter.options.addEventListener("change", event => {
        if (!event.target.matches('input[type="checkbox"]')) return;
        const rows = calculateSapBreakdown(state.breakdownData)[kind];
        if (state[filter.selection] === null) state[filter.selection] = new Set(rows.map(row => row.name));
        if (event.target.checked) state[filter.selection].add(event.target.value);
        else state[filter.selection].delete(event.target.value);
        state.breakdownCross = null;
        renderBreakdownCharts(calculateSapBreakdown(state.breakdownData));
    });
    filter.all.addEventListener("click", () => selectBreakdownItems(kind, true));
    filter.none.addEventListener("click", () => selectBreakdownItems(kind, false));
}

function selectBreakdownItems(kind, selectAll) {
    const filter = breakdownFilters[kind];
    state[filter.selection] = selectAll ? null : new Set();
    state.breakdownCross = null;
    if (state.breakdownData) {
        const result = calculateSapBreakdown(state.breakdownData);
        if (result) renderBreakdownCharts(result);
    }
}

function renderBreakdownFilter(kind, rows) {
    const filter = breakdownFilters[kind];
    const selected = state[filter.selection];
    const ordered = [...rows].sort((a, b) => a.name.localeCompare(b.name, "es", { numeric: true }));
    const signature = JSON.stringify(ordered.map(row => row.name));
    if (filter.signature !== signature) {
        filter.options.innerHTML = ordered.map(row => `<label><input type="checkbox" value="${escapeHtml(row.name)}"><span>${escapeHtml(row.name)}</span></label>`).join("");
        filter.signature = signature;
    }
    filter.options.querySelectorAll('input[type="checkbox"]').forEach(input => {
        input.checked = selected === null || selected.has(input.value);
    });
    const visible = selected === null ? rows : rows.filter(row => selected.has(row.name));
    filter.summary.textContent = selected === null ? `Todas las ${filter.label}`
        : visible.length === 1 ? `1 ${filter.singular} seleccionada` : `${visible.length} ${filter.label} seleccionadas`;
    return visible;
}

function renderBreakdownCharts(result) {
    let machines = renderBreakdownFilter("machines", result.machines);
    let stations = renderBreakdownFilter("stations", result.stations);
    const cross = state.breakdownCross;
    elements.sapBreakdownMachineCaption.textContent = "Parada de cada máquina / tiempo calendario de esa máquina. Seleccione una máquina para ver sus estaciones.";
    elements.sapBreakdownStationCaption.textContent = "Aporte de cada estación al tiempo calendario de todas las máquinas. Seleccione una estación para ver sus máquinas.";
    let machineEmpty = "Seleccione al menos una opción.";
    let stationEmpty = "Seleccione al menos una opción.";
    if (cross?.kind === "machines") {
        const machine = result.machines.find(row => row.name === cross.key);
        if (machine) {
            if (!machines.includes(machine)) machines = [...machines, machine];
            stations = machine.stations;
            stationEmpty = "Sin paradas confirmadas para esta máquina.";
            elements.sapBreakdownStationCaption.textContent = `Estaciones de ${machine.name} · total ${formatBreakdownPercent(machine.percent)}. Base: tiempo calendario de esa máquina; paleta de estaciones temporalmente ignorada. La suma puede variar por redondeo.`;
        } else state.breakdownCross = null;
    } else if (cross?.kind === "stations") {
        const station = result.stations.find(row => row.key === cross.key);
        if (station) {
            if (!stations.includes(station)) stations = [...stations, station];
            machines = result.machines.flatMap(machine => {
                const contribution = machine.stations.find(row => row.key === station.key);
                return contribution ? [{ name: machine.name, minutes: contribution.minutes, percent: contribution.minutes * 100 / result.areaBasis }] : [];
            }).sort((a, b) => b.minutes - a.minutes || a.name.localeCompare(b.name));
            machineEmpty = "Sin paradas confirmadas para esta estación.";
            elements.sapBreakdownMachineCaption.textContent = `Máquinas de ${station.name} · total ${formatBreakdownPercent(station.percent)}. Base: tiempo calendario del área; paleta de máquinas temporalmente ignorada. La suma puede variar por redondeo.`;
        } else state.breakdownCross = null;
    }
    renderSapBreakdownRows(elements.sapBreakdownMachines, machines, "machines", machineEmpty);
    renderSapBreakdownRows(elements.sapBreakdownStations, stations, "stations", stationEmpty);
}

function renderSapBreakdown() {
    const data = state.breakdownData;
    const result = calculateSapBreakdown(data);
    const coverage = data.sap_offenders_coverage;
    elements.sapBreakdownPeriod.textContent = `Acumulado · ${formatDateRange(data.start_date, data.end_date)}`;
    if (!result || !coverage || !coverage.available) {
        Object.values(breakdownFilters).forEach(filter => { filter.filter.hidden = true; });
        elements.sapBreakdownPercent.textContent = "N/D";
        elements.sapBreakdownMinutes.textContent = "Sin datos";
        elements.sapBreakdownBasis.textContent = "No hay datos suficientes para calcular el Breakdown SAP.";
        elements.sapBreakdownCoverage.textContent = coverage ? `Detalle SAP: ${coverage.available} de ${coverage.total} órdenes.` : "";
        elements.sapBreakdownExcludedButton.hidden = true;
        elements.sapBreakdownMachines.innerHTML = '<div class="chart-empty">Sin datos SAP disponibles.</div>';
        elements.sapBreakdownStations.innerHTML = '<div class="chart-empty">Sin datos SAP disponibles.</div>';
        elements.sapBreakdownOtherStations.textContent = "";
        return;
    }
    Object.values(breakdownFilters).forEach(filter => { filter.filter.hidden = false; });
    elements.sapBreakdownPercent.textContent = formatBreakdownPercent(result.percent);
    elements.sapBreakdownMinutes.textContent = `${formatSapMinutes(result.minutes)} min`;
    elements.sapBreakdownBasis.textContent = `${formatSapMinutes(result.minutes)} min / ${formatNumber(result.areaBasis)} min calendario · ${result.machines.length} máquinas · ${result.days} días.`;
    const excludedText = `${result.unassignedMachineMinutes.toLocaleString("es-CL", { maximumFractionDigits: 2 })} min`;
    elements.sapBreakdownCoverage.textContent = `Detalle SAP: ${coverage.available} de ${coverage.total} órdenes.`;
    elements.sapBreakdownExcludedButton.textContent = `Sin equipo: ${coverage.without_equipment || 0}; parada sin máquina o fuera del catálogo: ${excludedText}.`;
    elements.sapBreakdownExcludedButton.hidden = false;
    elements.sapBreakdownOtherStations.textContent = `${formatSapMinutes(result.unclassifiedStationMinutes)} min de máquinas conocidas no tienen estación identificada; se incluyen en el total y por máquina.`;
    renderBreakdownCharts(result);
}

async function showSapExcludedOrders() {
    const data = state.breakdownData;
    if (!data) return;
    const requestId = ++state.excludedRequest;
    elements.sapExcludedPeriod.textContent = `Período: ${formatDateRange(data.start_date, data.end_date)}.`;
    elements.sapExcludedContent.textContent = "Cargando órdenes SAP...";
    elements.sapExcludedDialog.showModal();
    try {
        const query = new URLSearchParams({ start_date: data.start_date, end_date: data.end_date });
        const response = await fetch(`/api/kpis/sap-excluded-orders?${query}`, { cache: "no-store" });
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.error || "No fue posible cargar las órdenes SAP.");
        if (requestId !== state.excludedRequest || !elements.sapExcludedDialog.open) return;
        const rows = renderSapOrderRows(payload.orders, true, true);
        elements.sapExcludedContent.innerHTML = `<p>Las paradas de avisos compartidos se cuentan una sola vez. Sin equipo no implica que falte la ubicación de la máquina.</p><div class="sap-offender-orders sap-excluded-orders"><table><caption>Órdenes sin equipo o con máquina fuera del catálogo</caption><thead><tr><th>Orden / aviso</th><th>Máquina</th><th>Motivo / equipo SAP</th><th>Breakdown</th><th>Título de la orden</th><th>Autor del aviso</th><th>Fecha</th><th>Defecto</th><th>Parada</th></tr></thead><tbody>${rows || '<tr><td colspan="9">No hay órdenes sin equipo o fuera del catálogo para este período.</td></tr>'}</tbody></table></div>`;
    } catch (error) {
        if (requestId === state.excludedRequest && elements.sapExcludedDialog.open) elements.sapExcludedContent.textContent = error.message;
    }
}

function sapOffendersRange() {
    return selectedRange(elements.sapOffendersStart, elements.sapOffendersEnd);
}

async function loadSapOffenders() {
    const requestId = ++state.sapOffendersRequest;
    state.sapOffendersData = null;
    elements.sapOffendersChart.after(elements.sapOffendersDetail);
    elements.sapOffendersDetail.textContent = "";
    elements.sapOffendersTitle.textContent = "Parada por equipo";
    elements.sapOffendersCoverage.textContent = "";
    elements.sapOffendersTotal.textContent = "";
    renderSapOffenderTotals([]);
    elements.sapOffendersChart.textContent = "Cargando ofensores SAP...";
    elements.sapMachinesChart.textContent = "Cargando máquinas SAP...";
    elements.sapMachinesDetail.textContent = "";
    try {
        const range = sapOffendersRange();
        const response = await fetch(`/api/kpis/sap-breakdown?${new URLSearchParams(range)}`, { cache: "no-store" });
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.error || "No fue posible cargar los ofensores SAP.");
        if (requestId !== state.sapOffendersRequest) return;
        state.sapOffendersData = payload;
        renderSapOffenders();
    } catch (error) {
        if (requestId === state.sapOffendersRequest) {
            elements.sapOffendersChart.textContent = "No fue posible mostrar los ofensores SAP para el período seleccionado.";
            elements.sapMachinesChart.textContent = "No fue posible mostrar las máquinas para el período seleccionado.";
            showToast(error.message, true);
        }
    }
}

function renderMetrics() {
    const effort = state.data.orders.reduce((sum, order) => sum + (order.work || 0), 0);
    elements.mttrTotal.textContent = `${formatNumber(state.data.sap_mttr_minutes)} min`;
    elements.effortTotal.textContent = `${formatNumber(effort)} h`;
    elements.apsLostMinutes.textContent = `${formatNumber(state.data.aps_lost_minutes)} min`;
    elements.sapDowntimeTotal.textContent = `${formatNumber(state.data.sap_downtime_minutes)} min`;
}

function renderMttr() {
    const rows = Object.entries(state.data.by_shift || {}).map(([shift, bucket]) => `
        <tr>
            <td class="table-primary">${escapeHtml(shift)}</td>
            <td>${formatNumber(bucket.orders_total)}</td>
            <td>${formatNumber(bucket.mttr_minutes)} min</td>
            <td>${formatNumber(bucket.orders_with_downtime)}</td>
            <td class="downtime-cell">${formatNumber(bucket.downtime_minutes)}</td>
            <td class="work-cell">${Number(bucket.effort_hours || 0).toLocaleString("es-CL", { maximumFractionDigits: 2 })}</td>
            <td>${formatNumber(bucket.orders_with_work)}</td>
        </tr>`).join("");
    elements.mttrRows.innerHTML = rows;
    elements.mttrEmpty.querySelector("p").textContent = "No hay órdenes cerradas para el período.";
    elements.mttrEmpty.hidden = rows.length > 0;
}

function formatDateRange(startDate, endDate) {
    const format = value => new Date(`${value}T00:00:00`).toLocaleDateString("es-CL", {
        day: "2-digit", month: "short", year: "numeric",
    });
    return `${format(startDate)} - ${format(endDate)}`;
}

function renderMttrRankings() {
    const rankings = state.data.mttr_rankings || {};
    elements.monthlyMttrDetail.textContent = "";
    const metric = { key: "mttr_minutes", label: "MTTR", unit: "min", orderKey: "orders_with_downtime", totalKey: "downtime_minutes", totalUnit: "min", className: "mttr-ranking", onSelect: showMttrIncidents };
    renderShiftRanking(rankings.period, elements.monthlyMttrTitle, elements.monthlyMttrBest, elements.monthlyMttrChart, "del período", metric);
}

function showMttrIncidents(shift) {
    const orders = (state.data.orders || [])
        .filter(order => order.shift === shift && Number(order.downtime) > 0)
        .sort((first, second) => Number(second.downtime) - Number(first.downtime) || String(first.sap_order).localeCompare(String(second.sap_order)));
    const seen = new Set();
    const incidents = orders.filter(order => {
        const key = String(order.sap_order || "").trim().replace(/^0+/, "");
        if (key && seen.has(key)) return false;
        if (key) seen.add(key);
        return true;
    }).slice(0, 3);
    const parts = mttrObjectParts(state.data.sap_offenders || []);
    const rows = incidents.map(order => {
        const key = String(order.sap_order || "").trim().replace(/^0+/, "");
        const subsystem = String(order.subsystem || "").trim();
        const fallback = subsystem && !/^(?:L504-)?HF\s*-?\s*\d{3}$/i.test(subsystem) ? subsystem : "";
        const part = parts.get(key)?.join(" / ") || fallback || "Sin identificar";
        return `<tr><td>${escapeHtml(order.sap_order || "Sin orden")}</td><td>${escapeHtml(order.machine || "Sin identificar")}</td><td>${escapeHtml(part)}</td><td>${escapeHtml(order.occurred_at || "—")}</td><td>${formatNumber(order.downtime)} min</td></tr>`;
    }).join("");
    elements.monthlyMttrDetail.innerHTML = `<strong>Turno ${escapeHtml(shift)} · ${escapeHtml(formatDateRange(state.data.start_date, state.data.end_date))}</strong><div class="sap-offender-orders"><table><caption>Mayores incidentes por minutos de parada SAP</caption><thead><tr><th>Orden</th><th>Máquina</th><th>Parte objeto</th><th>Fecha</th><th>Parada</th></tr></thead><tbody>${rows || '<tr><td colspan="5">Sin incidentes con parada en este período.</td></tr>'}</tbody></table></div>`;
}

function mttrObjectParts(offenders) {
    const parts = new Map();
    for (const offender of offenders) {
        const station = String(offender.station || "").trim();
        if (!station) continue;
        for (const order of offender.orders || []) {
            const key = String(order.sap_order || "").trim().replace(/^0+/, "");
            if (!key) continue;
            if (!parts.has(key)) parts.set(key, []);
            if (!parts.get(key).includes(station)) parts.get(key).push(station);
        }
    }
    return parts;
}

function setupSystemComparison() {
    const root = document.createElement("div");
    root.id = "systemComparison";
    root.innerHTML = `
        <section class="section-heading" aria-labelledby="systemComparisonHeading">
            <div><p class="section-index">SAP · SISTEMAS</p><h2 id="systemComparisonHeading">Comparación de sistemas por turno</h2></div>
            <div class="sap-offenders-filters" aria-label="Período de comparación de sistemas">
                <label class="date-field">Desde<input type="text" id="systemComparisonStart" aria-label="Fecha inicial de comparación de sistemas"></label>
                <label class="date-field">Hasta<input type="text" id="systemComparisonEnd" aria-label="Fecha final de comparación de sistemas"></label>
            </div>
        </section>
        <section class="breakdown-grid breakdown-grid-single" aria-label="Comparación de paradas por sistema y turno">
            <article class="breakdown-panel">
                <div class="system-comparison-controls">
                    <label>Sistema<select id="systemComparisonSelect" aria-label="Sistema a comparar"></select></label>
                </div>
                <p class="sap-breakdown-caption">Minutos acumulados de parada SAP, no MTTR. Seleccione un turno para ver sus tres órdenes con mayor parada.</p>
                <p class="sap-breakdown-caption" id="systemComparisonCoverage" aria-live="polite"></p>
                <div id="systemComparisonChart" class="system-comparison-chart" aria-live="polite">Cargando comparación...</div>
                <div id="systemComparisonDetail" class="sap-offenders-detail" aria-live="polite"></div>
            </article>
        </section>`;
    elements.monthlyMttrChart.closest("section").after(root);
    systemComparison = {
        start: root.querySelector("#systemComparisonStart"),
        end: root.querySelector("#systemComparisonEnd"),
        select: root.querySelector("#systemComparisonSelect"),
        coverage: root.querySelector("#systemComparisonCoverage"),
        chart: root.querySelector("#systemComparisonChart"),
        detail: root.querySelector("#systemComparisonDetail"),
        request: 0, data: null, selected: "",
    };
    initializeDateRange(systemComparison.start, systemComparison.end, loadSystemComparison);
    systemComparison.select.addEventListener("change", () => {
        systemComparison.selected = systemComparison.select.value;
        renderSystemComparisonChart();
    });
}

function calculateSystemComparison(data) {
    const references = new Map();
    const noticeOrders = new Map();
    const keyOf = value => String(value || "").trim().replace(/^0+/, "");
    for (const offender of data.sap_offenders || []) {
        const station = String(offender.station || "").trim();
        for (const order of offender.orders || []) {
            const key = keyOf(order.sap_order);
            if (!key) continue;
            if (!references.has(key)) references.set(key, { stations: new Set(), notices: new Set(), circumstance: "", detail: "" });
            const reference = references.get(key);
            if (station) reference.stations.add(station);
            if (!reference.circumstance && String(order.circumstance || "").trim()) reference.circumstance = order.circumstance;
            if (!reference.detail && String(order.detail || "").trim()) reference.detail = order.detail;
            const notice = keyOf(order.notification);
            if (notice) {
                reference.notices.add(notice);
                if (!noticeOrders.has(notice)) noticeOrders.set(notice, new Set());
                noticeOrders.get(notice).add(key);
            }
        }
    }
    const unique = new Map();
    let withoutOrder = 0;
    for (const order of data.orders || []) {
        const minutes = Number(order.downtime);
        if (!Number.isFinite(minutes) || minutes <= 0 || !["A", "B", "C", "D"].includes(order.shift)) continue;
        const key = keyOf(order.sap_order);
        if (!key) {
            withoutOrder += 1;
            continue;
        }
        if (!unique.has(key)) unique.set(key, { shift: order.shift, minutes, conflict: false, data: order });
        else if (unique.get(key).shift !== order.shift || unique.get(key).minutes !== minutes) unique.get(key).conflict = true;
    }
    const totals = new Map();
    let missing = withoutOrder;
    let ambiguous = 0;
    for (const [key, order] of unique) {
        const reference = references.get(key);
        if (order.conflict || (reference && (reference.stations.size > 1 || reference.notices.size > 1
            || [...reference.notices].some(notice => noticeOrders.get(notice).size > 1)))) {
            ambiguous += 1;
            continue;
        }
        if (!reference || reference.stations.size !== 1) {
            missing += 1;
            continue;
        }
        const station = [...reference.stations][0];
        if (!totals.has(station)) totals.set(station, {
            shifts: { A: 0, B: 0, C: 0, D: 0 },
            orders: { A: [], B: [], C: [], D: [] },
        });
        const group = totals.get(station);
        group.shifts[order.shift] += order.minutes;
        group.orders[order.shift].push({
            ...order.data,
            circumstance: reference.circumstance,
            detail: reference.detail || order.data.detail,
        });
    }
    const systems = [...totals].map(([name, group]) => ({
        name, shifts: group.shifts, orders: group.orders,
        total: Object.values(group.shifts).reduce((sum, value) => sum + value, 0),
    })).sort((first, second) => second.total - first.total || first.name.localeCompare(second.name, "es"));
    return { systems, total: unique.size + withoutOrder, missing, ambiguous };
}

async function loadSystemComparison() {
    const current = systemComparison;
    const request = ++current.request;
    current.data = null;
    current.select.innerHTML = '<option value="">Cargando sistemas...</option>';
    current.coverage.textContent = "";
    current.detail.textContent = "";
    current.chart.textContent = "Cargando comparación...";
    try {
        const range = selectedRange(current.start, current.end);
        const response = await fetch(`/api/kpis?${new URLSearchParams(range)}`, { cache: "no-store" });
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.error || "No fue posible cargar la comparación.");
        if (request !== current.request) return;
        current.data = calculateSystemComparison(payload);
        if (!current.data.systems.some(item => item.name === current.selected)) current.selected = current.data.systems[0]?.name || "";
        current.coverage.textContent = `${formatNumber(current.data.total - current.data.missing - current.data.ambiguous)} de ${formatNumber(current.data.total)} órdenes con parada tienen sistema identificado. Sin identificar: ${formatNumber(current.data.missing)} · Ambiguas o con aviso compartido: ${formatNumber(current.data.ambiguous)}. Estas órdenes no se suman.`;
        renderSystemComparisonOptions();
        renderSystemComparisonChart();
    } catch (error) {
        if (request !== current.request) return;
        current.select.innerHTML = '<option value="">Sin sistemas disponibles</option>';
        current.chart.textContent = error.message;
        showToast(error.message, true);
    }
}

function renderSystemComparisonOptions() {
    const current = systemComparison;
    if (!current.data) return;
    const systems = [...current.data.systems].sort((a, b) => a.name.localeCompare(b.name, "es", { sensitivity: "base", numeric: true }));
    current.select.innerHTML = systems.map(item => `<option value="${escapeHtml(item.name)}">${escapeHtml(item.name)}</option>`).join("")
        || '<option value="">Sin sistemas disponibles</option>';
    current.select.value = current.selected;
}

function renderSystemComparisonChart() {
    const current = systemComparison;
    current.detail.textContent = "";
    const system = current.data?.systems.find(item => item.name === current.selected);
    if (!system) {
        current.chart.textContent = "No hay sistemas identificados con parada para este período.";
        return;
    }
    const maximum = Math.max(...Object.values(system.shifts), 1);
    const minutes = value => Number(value).toLocaleString("es-CL", { maximumFractionDigits: 2 });
    current.chart.innerHTML = `<h3>${escapeHtml(system.name)}</h3>${["A", "B", "C", "D"].map(shift => {
        const value = system.shifts[shift];
        return `<button type="button" class="system-comparison-row" data-shift="${shift}" aria-label="Turno ${shift}: ${minutes(value)} minutos. Ver principales órdenes." aria-pressed="false"><span>Turno ${shift}</span><span class="system-comparison-track" aria-hidden="true"><span style="width:${value / maximum * 100}%"></span></span><strong>${minutes(value)} min</strong></button>`;
    }).join("")}`;
    current.chart.querySelectorAll("button[data-shift]").forEach(button => {
        button.addEventListener("click", () => {
            current.chart.querySelectorAll("button[data-shift]").forEach(item => item.setAttribute("aria-pressed", String(item === button)));
            showSystemComparisonOrders(system, button.dataset.shift);
        });
    });
}

function showSystemComparisonOrders(system, shift) {
    const incidents = [...system.orders[shift]]
        .sort((first, second) => Number(second.downtime) - Number(first.downtime)
            || String(first.sap_order).localeCompare(String(second.sap_order)))
        .slice(0, 3);
    const rows = incidents.map(order => `<tr><td>${escapeHtml(order.sap_order || "Sin orden")}</td><td>${escapeHtml(order.machine || "Sin identificar")}</td><td class="sap-offender-order-title"><span class="table-primary">${escapeHtml(order.description || "Sin título")}</span>${renderSapOrderCircumstance(order)}</td><td>${escapeHtml(order.occurred_at || "—")}</td><td>${formatSapMinutes(order.downtime)} min</td></tr>`).join("");
    systemComparison.detail.innerHTML = `<strong>${escapeHtml(system.name)} · Turno ${escapeHtml(shift)}</strong><div class="sap-offender-orders"><table><caption>Tres órdenes con mayor parada entre las incluidas en estos minutos</caption><thead><tr><th>Orden</th><th>Máquina</th><th>Título de la orden</th><th>Fecha</th><th>Parada</th></tr></thead><tbody>${rows || '<tr><td colspan="5">Sin órdenes con parada para este turno.</td></tr>'}</tbody></table></div>`;
}

function renderHourManRankings() {
    const periods = state.data.hour_man_by_shift || {};
    const metric = { key: "work_hours", label: "Horas Hombre", unit: "h", orderKey: "orders_with_work", totalKey: "work_hours", totalUnit: "h", className: "hour-man-ranking", ranked: false, total: true };
    renderShiftRanking(periods.period, elements.monthlyHourManTitle, elements.monthlyHourManBest, elements.monthlyHourManChart, "del período", metric);
}

function closeSapOffenderDetail() {
    elements.sapOffendersDetail.textContent = "";
    elements.sapMachinesDetail.textContent = "";
}

function renderSapOffenders() {
    const offenders = state.sapOffendersData.sap_offenders || [];
    const coverage = state.sapOffendersData.sap_offenders_coverage || { available: 0, total: 0 };
    elements.sapOffendersTitle.textContent = `Parada por equipo · ${formatDateRange(state.sapOffendersData.start_date, state.sapOffendersData.end_date)}`;
    elements.sapOffendersCoverage.textContent = `${formatNumber(coverage.available)} de ${formatNumber(coverage.total)} avisos con detalle SAP${coverage.without_equipment ? ` · ${formatNumber(coverage.without_equipment)} paradas sin equipo` : ""}`;
    elements.sapOffendersTotal.textContent = `${formatSapMinutes(offenders.reduce((sum, item) => sum + item.minutes, 0))} min`;
    renderSapOffenderTotals(offenders);
    renderSapEquipmentFilter();
    renderSapMachineFilter();
    renderSapMachines();
    renderSapOffenderChart();
}

function renderSapOffenderChart() {
    const offenders = filterSapOffenders(groupSapOffendersByEquipment(state.sapOffendersData?.sap_offenders || []), state.selectedSapEquipment);
    elements.sapOffendersChart.after(elements.sapOffendersDetail);
    elements.sapOffendersDetail.textContent = "";
    if (!offenders.length) {
        elements.sapOffendersChart.innerHTML = `<div class="chart-empty">Sin paradas para los equipos seleccionados.</div>`;
        return;
    }
    const displayed = offenders.slice(0, 8);
    const maximum = Math.max(...displayed.map(item => item.minutes), 1);
    elements.sapOffendersChart.innerHTML = displayed.map((item, index) => {
        const label = formatSapOffenderName(item);
        const detail = [label, `${formatSapMinutes(item.minutes)} min`, ...sapOffenderBreakdown(item).map(([name, minutes]) => `${name}: ${formatSapMinutes(minutes)} min`)].join(" · ");
        const width = Math.max(0, Math.min(100, item.minutes / maximum * 100));
        return `<div class="sap-offender-row"><span class="sap-offender-name"><b>${index + 1}.</b> ${escapeHtml(label)}</span><button type="button" class="sap-offender-bar" aria-label="${escapeHtml(detail)}" title="${escapeHtml(detail)}"><span style="width:${width}%"></span></button><strong>${formatSapMinutes(item.minutes)} min</strong></div>`;
    }).join("");
    elements.sapOffendersChart.querySelectorAll(".sap-offender-bar").forEach((button, index) => {
        const showDetail = () => {
            const item = displayed[index];
            const label = formatSapOffenderName(item);
            const orders = renderSapOrderRows(item.orders || [], true);
            const breakdown = sapOffenderBreakdown(item).map(([name, minutes]) => `<span>${name}: <b>${formatSapMinutes(minutes)} min</b></span>`).join("");
            elements.sapOffendersDetail.innerHTML = `<strong>${escapeHtml(label)}</strong><span>Equipo SAP: <b>${escapeHtml(item.equipment)}</b></span>${breakdown}<div class="sap-offender-orders"><table><caption>Órdenes asociadas</caption><thead><tr><th>Orden</th><th>Máquina</th><th>Título de la orden</th><th>Fecha</th><th>Defecto</th><th>Parada</th></tr></thead><tbody>${orders || `<tr><td colspan="6">Sin órdenes disponibles.</td></tr>`}</tbody></table></div>`;
            button.closest(".sap-offender-row").after(elements.sapOffendersDetail);
        };
        button.addEventListener("click", showDetail);
    });
}

function groupSapOffendersByEquipment(offenders) {
    const groups = new Map();
    for (const offender of offenders) {
        const equipment = String(offender.equipment || "").trim();
        const match = equipment.match(/^(?:L504-)?HF\d{3}-(\d{6})$/i);
        const key = match ? match[1] : equipment;
        if (!groups.has(key)) groups.set(key, { equipment: key, station: offender.station || "", minutes: 0, electrical_minutes: 0, mechanical_minutes: 0, other_minutes: 0, orders: [] });
        const group = groups.get(key);
        if (!group.station && offender.station) group.station = offender.station;
        for (const field of ["minutes", "electrical_minutes", "mechanical_minutes", "other_minutes"]) group[field] += Number(offender[field] || 0);
        group.orders.push(...(offender.orders || []).map(order => ({ ...order, machine: offender.machine || "" })));
    }
    for (const group of groups.values()) group.orders.sort((first, second) => Number(second.minutes || 0) - Number(first.minutes || 0));
    return [...groups.values()].sort((first, second) => second.minutes - first.minutes || first.equipment.localeCompare(second.equipment));
}

function filterSapOffenders(offenders, selectedEquipment) {
    return selectedEquipment === null ? offenders : offenders.filter(item => selectedEquipment.has(item.equipment));
}

function selectSapEquipment(selectAll) {
    state.selectedSapEquipment = selectAll ? null : new Set();
    renderSapEquipmentFilter();
    renderSapOffenderChart();
}

function renderSapEquipmentFilter() {
    updateSapEquipmentSummary();
    renderSapEquipmentOptions();
}

function updateSapEquipmentSummary() {
    const offenders = groupSapOffendersByEquipment(state.sapOffendersData?.sap_offenders || []);
    const selected = filterSapOffenders(offenders, state.selectedSapEquipment).length;
    elements.sapEquipmentSummary.textContent = state.selectedSapEquipment === null ? "Todos los equipos" : `${selected} equipos seleccionados`;
}

function renderSapEquipmentOptions() {
    const query = elements.sapEquipmentSearch.value.trim().toLocaleLowerCase("es-CL");
    const offenders = groupSapOffendersByEquipment(state.sapOffendersData?.sap_offenders || [])
        .sort((first, second) => formatSapOffenderName(first).localeCompare(formatSapOffenderName(second), "es-CL", { numeric: true }));
    const matches = offenders.filter(item => `${formatSapOffenderName(item)} ${item.equipment}`.toLocaleLowerCase("es-CL").includes(query));
    elements.sapEquipmentOptions.innerHTML = matches.map(item => {
        const label = formatSapOffenderName(item);
        const checked = state.selectedSapEquipment === null || state.selectedSapEquipment.has(item.equipment);
        const description = label === item.equipment || /^\d{6}$/.test(item.equipment) ? label : `${label} (${item.equipment})`;
        return `<label><input type="checkbox" value="${escapeHtml(item.equipment)}" ${checked ? "checked" : ""}><span>${escapeHtml(description)}</span></label>`;
    }).join("") || '<p class="sap-equipment-empty">Sin equipos para esta búsqueda.</p>';
}

function renderSapOffenderTotals(offenders) {
    const sum = field => offenders.reduce((total, item) => total + Number(item[field] || 0), 0);
    const electrical = sum("electrical_minutes");
    const mechanical = sum("mechanical_minutes");
    const other = sum("other_minutes");
    const total = electrical + mechanical + other;
    elements.sapOffendersElectrical.textContent = `${formatSapMinutes(electrical)} min`;
    elements.sapOffendersMechanical.textContent = `${formatSapMinutes(mechanical)} min`;
    elements.sapOffendersOther.textContent = `${formatSapMinutes(other)} min`;
    elements.sapOffendersOtherGroup.hidden = other <= 0;
    elements.sapOffendersDonut.style.setProperty("--electric-end", `${total ? electrical / total * 100 : 0}%`);
    elements.sapOffendersDonut.style.setProperty("--mechanical-end", `${total ? (electrical + mechanical) / total * 100 : 0}%`);
    elements.sapOffendersDonut.setAttribute("aria-label", `Eléctrico ${formatSapMinutes(electrical)} min, mecánico ${formatSapMinutes(mechanical)} min, otros ${formatSapMinutes(other)} min`);
    elements.sapOffendersDonutTotal.textContent = formatSapMinutes(total);
}

function renderSapOrderRows(orders, includeMachine = false, includeExcluded = false) {
    const labels = { electrical: "Eléctrico", mechanical: "Mecánico", unknown: "Otro o sin clasificar" };
    return orders.map(order => {
        const author = String(order.author || "").trim();
        const name = String(order.author_name || "").trim();
        const authorText = name && name.toLocaleUpperCase("es") !== author.toLocaleUpperCase("es")
            ? `<span class="table-primary">${escapeHtml(name)}</span><span class="table-secondary">${escapeHtml(author)}</span>`
            : `<span class="table-primary">${escapeHtml(author || "No identificado")}</span>`;
        const minutes = includeExcluded ? Number(order.minutes || 0).toLocaleString("es-CL", { maximumFractionDigits: 2 }) : formatSapMinutes(order.minutes);
        return `<tr><td>${escapeHtml(order.sap_order || "Sin orden")}${includeExcluded ? `<span class="table-secondary">${escapeHtml(order.notification || "Sin aviso")}</span>` : ""}</td>${includeMachine ? `<td>${escapeHtml(order.machine || "Sin identificar")}</td>` : ""}${includeExcluded ? `<td>${escapeHtml(order.reason)}${order.equipment ? `<span class="table-secondary">${escapeHtml(order.equipment)}</span>` : ""}</td><td>${order.included ? "Incluida" : "Excluida"}</td>` : ""}<td class="sap-offender-order-title"><span class="table-primary">${escapeHtml(order.description || "Sin título")}</span>${renderSapOrderCircumstance(order)}</td>${includeExcluded ? `<td>${authorText}</td>` : ""}<td>${escapeHtml(order.occurred_at || "—")}</td><td>${escapeHtml(labels[order.defect_type] || labels.unknown)}</td><td>${minutes} min${order.shared_notification ? '<span class="table-secondary">Aviso compartido, no suma nuevamente</span>' : ""}</td></tr>`;
    }).join("");
}

function selectSapMachines(selectAll) {
    state.selectedSapMachines = new Set(selectAll ? state.sapOffendersData?.sap_machines || [] : []);
    renderSapMachineFilter();
    renderSapMachines();
}

function renderSapMachineFilter() {
    const machines = state.sapOffendersData?.sap_machines || [];
    if (state.selectedSapMachines === null) state.selectedSapMachines = new Set(machines);
    updateSapMachineSummary();
    elements.sapMachinesOptions.innerHTML = machines.map(machine => `<label><input type="checkbox" value="${escapeHtml(machine)}" ${state.selectedSapMachines.has(machine) ? "checked" : ""}>${escapeHtml(machine)}</label>`).join("");
}

function updateSapMachineSummary() {
    const machines = state.sapOffendersData?.sap_machines || [];
    elements.sapMachinesSummary.textContent = state.selectedSapMachines.size === machines.length
        ? "Todas las máquinas" : `${state.selectedSapMachines.size} máquinas seleccionadas`;
}

function groupSapOffendersByMachine(offenders, selectedMachines) {
    const groups = new Map();
    for (const offender of offenders) {
        if (!selectedMachines.has(offender.machine)) continue;
        if (!groups.has(offender.machine)) groups.set(offender.machine, { machine: offender.machine, minutes: 0, orders: [] });
        const group = groups.get(offender.machine);
        group.minutes += Number(offender.minutes || 0);
        group.orders.push(...(offender.orders || []));
    }
    return [...groups.values()].sort((first, second) => second.minutes - first.minutes || first.machine.localeCompare(second.machine));
}

function renderSapMachines() {
    const data = state.sapOffendersData;
    if (!data) return;
    const offenders = data.sap_offenders || [];
    const machines = new Set(data.sap_machines || []);
    const unassigned = offenders.filter(item => !machines.has(item.machine)).reduce((total, item) => total + Number(item.minutes || 0), 0);
    elements.sapMachinesUnassigned.hidden = unassigned <= 0;
    elements.sapMachinesUnassigned.textContent = `${formatSapMinutes(unassigned)} min sin máquina HF identificada`;
    elements.sapMachinesTitle.textContent = `Parada por máquina · ${formatDateRange(data.start_date, data.end_date)}`;
    elements.sapMachinesDetail.textContent = "";
    const groups = groupSapOffendersByMachine(offenders, state.selectedSapMachines);
    if (!groups.length) {
        elements.sapMachinesChart.innerHTML = '<div class="chart-empty">Sin paradas para las máquinas seleccionadas.</div>';
        return;
    }
    const maximum = Math.max(...groups.map(group => group.minutes), 1);
    elements.sapMachinesChart.innerHTML = `<div class="sap-machine-bars">${groups.map(group => `<div class="sap-machine-column"><strong>${formatSapMinutes(group.minutes)}</strong><button type="button" class="sap-machine-bar" style="--bar-height:${group.minutes / maximum * 190}px" aria-label="${escapeHtml(group.machine)}: ${formatSapMinutes(group.minutes)} minutos"></button><span>${escapeHtml(group.machine)}</span></div>`).join("")}</div>`;
    elements.sapMachinesChart.querySelectorAll(".sap-machine-bar").forEach((button, index) => {
        const showDetail = () => showSapMachineDetail(groups[index]);
        button.addEventListener("click", showDetail);
    });
}

function showSapMachineDetail(group) {
    const orders = [...group.orders].sort((first, second) => Number(second.minutes || 0) - Number(first.minutes || 0));
    const rows = renderSapOrderRows(orders);
    elements.sapMachinesDetail.innerHTML = `<strong>${escapeHtml(group.machine)} · ${formatSapMinutes(group.minutes)} min</strong><div class="sap-offender-orders"><table><caption>Órdenes asociadas</caption><thead><tr><th>Orden</th><th>Título de la orden</th><th>Fecha</th><th>Defecto</th><th>Parada</th></tr></thead><tbody>${rows || '<tr><td colspan="5">Sin órdenes disponibles.</td></tr>'}</tbody></table></div>`;
}

function sapOffenderBreakdown(item) {
    return [["Eléctrico", item.electrical_minutes], ["Mecánico", item.mechanical_minutes], ["Otros o sin clasificar", item.other_minutes]].filter(([, minutes]) => Number(minutes) > 0);
}

async function syncSapOffenders() {
    elements.syncSapOffenders.disabled = true;
    try {
        const response = await fetch("/api/kpis/sap-offenders/sync", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify(sapOffendersRange()),
        });
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.error || "No fue posible actualizar SAP.");
        showToast("Actualizando detalles SAP.");
        await waitForSapOffenders();
        await Promise.all([loadSapOffenders(), loadBreakdown()]);
        showToast("Actualización SAP finalizada.");
    } catch (error) {
        showToast(error.message, true);
    } finally {
        elements.syncSapOffenders.disabled = false;
    }
}

async function waitForSapOffenders() {
    for (let attempt = 0; attempt < 140; attempt += 1) {
        await new Promise(resolve => setTimeout(resolve, 2000));
        const response = await fetch("/api/kpis/sap-offenders/sync/status", { cache: "no-store" });
        if (!response.ok) throw new Error("No fue posible comprobar la actualización SAP.");
        const payload = await response.json();
        if (payload.status === "succeeded") return;
        if (payload.status !== "running") throw new Error("La actualización SAP no se completó.");
    }
    throw new Error("La actualización SAP superó el tiempo disponible.");
}

function renderShiftRanking(period, titleElement, bestElement, container, label, metric) {
    const shifts = period?.shifts || [];
    titleElement.textContent = `Ranking ${label} · ${period ? formatDateRange(period.start_date, period.end_date) : ""}`;
    if (!shifts.length) {
        bestElement.textContent = "Sin datos";
        container.innerHTML = `<div class="chart-empty">No hay órdenes con ${metric.label} imputada para este período.</div>`;
        return;
    }
    bestElement.textContent = metric.ranked === false
        ? `${formatNumber(shifts.reduce((total, item) => total + Number(item.work_hours || 0), 0))} h imputadas`
        : `Mejor: Turno ${shifts[0].shift} · ${formatNumber(shifts[0][metric.key])} ${metric.unit}`;
    const width = 700;
    const height = 255;
    const padding = { left: 48, right: 25, top: 26, bottom: 42 };
    const maximum = Math.max(...shifts.map(item => Number(item[metric.key])), 1);
    const chartWidth = width - padding.left - padding.right;
    const chartHeight = height - padding.top - padding.bottom;
    const x = index => padding.left + index * chartWidth / Math.max(shifts.length - 1, 1);
    const y = value => padding.top + chartHeight - Number(value) / maximum * chartHeight;
    const grid = [0, .25, .5, .75, 1].map(ratio => {
        const value = maximum * ratio;
        const position = y(value);
        return `<line x1="${padding.left}" y1="${position}" x2="${width - padding.right}" y2="${position}" class="xy-grid"/><text x="${padding.left - 8}" y="${position + 4}" class="xy-y-label">${formatNumber(value)} ${metric.unit}</text>`;
    }).join("");
    const points = shifts.map((item, index) => `${x(index)},${y(item[metric.key])}`).join(" ");
    const area = `${padding.left},${height - padding.bottom} ${points} ${x(shifts.length - 1)},${height - padding.bottom}`;
    const labels = shifts.map((item, index) => `<text x="${x(index)}" y="${height - padding.bottom + 20}" text-anchor="middle" class="xy-x-label">${metric.ranked === false ? "Turno" : `#${item.rank} ·`} ${escapeHtml(item.shift)}</text>`).join("");
    const markers = shifts.map((item, index) => {
        const bestClass = metric.ranked !== false && item.rank === 1 ? " best" : "";
        const detail = metric.ranked === false
            ? `Turno ${item.shift} · ${formatNumber(item[metric.key])} h ${metric.total ? "imputadas" : "promedio"} · ${formatNumber(item[metric.orderKey])} órdenes`
            : `Turno ${item.shift} · Puesto ${item.rank} · ${formatNumber(item[metric.key])} ${metric.unit} ${metric.label} · ${formatNumber(item[metric.orderKey])} órdenes · ${formatNumber(item[metric.totalKey])} ${metric.totalUnit}`;
        const pointY = y(item[metric.key]);
        const labelY = metric.className === "hour-man-ranking" && pointY < padding.top + 24
            ? pointY + 20
            : pointY - 11;
        const role = metric.onSelect ? "button" : "img";
        const action = metric.onSelect ? " · Ver incidentes" : "";
        return `<g class="monthly-breakdown-point ${metric.className}-point${bestClass}" data-tooltip="${escapeHtml(detail)}" tabindex="0" role="${role}" aria-label="${escapeHtml(detail + action)}"${metric.onSelect ? ' aria-pressed="false"' : ""}><circle cx="${x(index)}" cy="${pointY}" r="6"/><text x="${x(index)}" y="${labelY}" class="offender-value">${formatNumber(item[metric.key])} ${metric.unit}</text></g>`;
    }).join("");
    container.innerHTML = `<div class="xy-tooltip" role="status" aria-live="polite"></div><svg class="monthly-breakdown-xy" viewBox="0 0 ${width} ${height}" role="${metric.onSelect ? "group" : "img"}" aria-label="${metric.ranked === false ? "Valor" : "Ranking"} ${label} de ${metric.label} por turno"><text x="${padding.left}" y="14" class="xy-axis-title">${metric.label} en ${metric.unit}</text>${grid}<polygon points="${area}" class="monthly-breakdown-area ${metric.className}-area"/><polyline points="${points}" class="monthly-breakdown-line ${metric.className}-line"/>${markers}${labels}</svg>`;
    const tooltip = container.querySelector(".xy-tooltip");
    const chartPoints = container.querySelectorAll(`.${metric.className}-point`);
    chartPoints.forEach((point, index) => {
        const showTooltip = () => { tooltip.textContent = point.dataset.tooltip; tooltip.classList.add("visible"); };
        point.addEventListener("mouseenter", showTooltip);
        point.addEventListener("mouseleave", () => tooltip.classList.remove("visible"));
        point.addEventListener("focus", showTooltip);
        point.addEventListener("blur", () => tooltip.classList.remove("visible"));
        if (metric.onSelect) {
            const select = () => {
                chartPoints.forEach(other => other.setAttribute("aria-pressed", String(other === point)));
                metric.onSelect(shifts[index].shift);
            };
            point.addEventListener("click", select);
            point.addEventListener("keydown", event => {
                if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    select();
                }
            });
        }
    });
}


