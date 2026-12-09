/**
 * Controlador del dashboard en el navegador.
 * Mantiene filtros locales, consulta la API Flask y transforma sus respuestas
 * en métricas, tablas, comparaciones OEE y formularios administrativos.
 */

// Estado compartido por todos los renderizadores y filtros de la página.
const state = { data: null, activeSapShift: "all", activeRedtagShift: "all", offenderMonth: "", apsMachineSelection: [], annualSubsystems: [], annualMachines: [], annualMonths: [], query: "", sapSort: { key: "downtime", direction: "desc" }, shiftReportLoading: false, technicianPerformanceData: null };

// Referencias reutilizadas para evitar búsquedas repetidas en el DOM.
const elements = {
    date: document.querySelector("#selectedDate"),
    redtagMonth: document.querySelector("#redtagMonth"),
    redtagDay: document.querySelector("#redtagDay"),
    palette: document.querySelector("#shiftPalette"),
    sapPalette: document.querySelector("#sapShiftPalette"),
    shiftPerformance: document.querySelector("#shiftPerformance"),
    sapRows: document.querySelector("#sapRows"),
    redtagRows: document.querySelector("#redtagRows"),
    sapEmpty: document.querySelector("#sapEmpty"),
    sapAssignmentNotice: document.querySelector("#sapAssignmentNotice"),
    redtagEmpty: document.querySelector("#redtagEmpty"),
    otherRedtagRows: document.querySelector("#otherRedtagRows"),
    otherRedtagEmpty: document.querySelector("#otherRedtagEmpty"),
    redtagAssignmentRows: document.querySelector("#redtagAssignmentRows"),
    redtagAssignmentEmpty: document.querySelector("#redtagAssignmentEmpty"),
    redtagAssignmentsDetail: document.querySelector("#redtagAssignmentsDetail"),
    technicianBars: document.querySelector("#technicianBars"),
    shiftSummary: document.querySelector("#shiftSummary"),
    toggleTechnicianPerformance: document.querySelector("#toggleTechnicianPerformance"),
    technicianPerformanceChart: document.querySelector("#technicianPerformanceChart"),
    technicianPerformanceMonth: document.querySelector("#technicianPerformanceMonth"),
    technicianPerformanceDay: document.querySelector("#technicianPerformanceDay"),
    technicianClosureChart: document.querySelector("#technicianClosureChart"),
    technicianClosureEmpty: document.querySelector("#technicianClosureEmpty"),
    technicianPerformanceDetail: document.querySelector("#technicianPerformanceDetail"),
    sourceStrip: document.querySelector(".source-strip"),
    sourceTitle: document.querySelector("#sourceTitle"),
    sourceDetail: document.querySelector("#sourceDetail"),
    openHyperdrive: document.querySelector("#openHyperdrive"),
    hyperdriveDialog: document.querySelector("#hyperdriveDialog"),
    hyperdriveCapture: document.querySelector("#hyperdriveCapture"),
    copyHyperdriveImage: document.querySelector("#copyHyperdriveImage"),
    hyperdriveHead: document.querySelector("#hyperdriveHead"),
    hyperdriveRows: document.querySelector("#hyperdriveRows"),
    hyperdriveDetail: document.querySelector("#hyperdriveDetail"),
    hyperdriveEnabled: document.querySelector("#hyperdriveEnabled"),
    hyperdriveDisabled: document.querySelector("#hyperdriveDisabled"),
    hyperdriveEnabledPercent: document.querySelector("#hyperdriveEnabledPercent"),
    hyperdriveDisabledPercent: document.querySelector("#hyperdriveDisabledPercent"),
    hyperdriveUpdated: document.querySelector("#hyperdriveUpdated"),
    hyperdriveEmpty: document.querySelector("#hyperdriveEmpty"),
    shiftBreakdownBars: document.querySelector("#shiftBreakdownBars"),
    monthlyBreakdownBars: document.querySelector("#monthlyBreakdownBars"),
    breakdownObjectiveChart: document.querySelector("#breakdownObjectiveChart"),
    offendersChart: document.querySelector("#offendersChart"),
    machineOffendersChart: document.querySelector("#machineOffendersChart"),
    machineOffendersOptions: document.querySelector("#machineOffendersOptions"),
    machineOffendersSummary: document.querySelector("#machineOffendersSummary"),
    offenderMonth: document.querySelector("#offenderMonth"),
    annualSubsystemChart: document.querySelector("#annualSubsystemChart"),
    annualMachineBreakdownChart: document.querySelector("#annualMachineBreakdownChart"),
    annualMachineBreakdownTitle: document.querySelector("#annualMachineBreakdownTitle"),
    annualMachineBreakdownTotal: document.querySelector("#annualMachineBreakdownTotal"),
    annualTiresEstimate: document.querySelector("#annualTiresEstimate"),
    annualCostEstimate: document.querySelector("#annualCostEstimate"),
    annualTiresEstimateSource: document.querySelector("#annualTiresEstimateSource"),
    annualSubsystemsOptions: document.querySelector("#annualSubsystemsOptions"),
    annualSubsystemsSummary: document.querySelector("#annualSubsystemsSummary"),
    annualMachinesOptions: document.querySelector("#annualMachinesOptions"),
    annualMachinesSummary: document.querySelector("#annualMachinesSummary"),
    annualMonthsOptions: document.querySelector("#annualMonthsOptions"),
    annualMonthsSummary: document.querySelector("#annualMonthsSummary"),
    generateShiftReport: document.querySelector("#generateShiftReport"),
    shiftReportDialog: document.querySelector("#shiftReportDialog"),
    copyShiftReport: document.querySelector("#copyShiftReport"),
    shiftReportCapture: document.querySelector("#shiftReportCapture"),
    shiftReportContent: document.querySelector("#shiftReportContent"),
    breakdownOrderDialog: document.querySelector("#breakdownOrderDialog"),
    breakdownOrderContent: document.querySelector("#breakdownOrderContent"),
    chartDetailDialog: document.querySelector("#chartDetailDialog"),
    chartDetailContent: document.querySelector("#chartDetailContent"),
    toast: document.querySelector("#toast"),
};

document.addEventListener("DOMContentLoaded", () => {
    window.lucide?.createIcons();
    initializeDatePicker();
    renderMonthOptions();
    bindEvents();
    loadDashboard();
});

/** Mantiene la fecha ISO para la API y presenta DD/MM/YY en el calendario. */
function initializeDatePicker() {
    if (!window.flatpickr) {
        elements.date.type = "date";
        elements.date.value = localIsoDate();
        return;
    }
    window.flatpickr(elements.date, {
        altInput: true,
        altFormat: "d/m/y",
        dateFormat: "Y-m-d",
        defaultDate: localIsoDate(),
        allowInput: false,
        onChange: () => { renderMonthOptions(); loadDashboard(); },
    });
}

/** Conecta controles, formularios y diálogos con sus acciones. */
function bindEvents() {
    elements.offenderMonth.addEventListener("change", event => { state.offenderMonth = event.target.value; renderBreakdowns(); });
    elements.machineOffendersOptions.addEventListener("change", updateMachineOffenderFilter);
    elements.annualSubsystemsOptions?.addEventListener("change", event => updateAnnualTicketFilter(event, "annualSubsystems"));
    elements.annualMachinesOptions?.addEventListener("change", event => updateAnnualTicketFilter(event, "annualMachines"));
    elements.annualMonthsOptions?.addEventListener("change", event => updateAnnualTicketFilter(event, "annualMonths"));
    document.addEventListener("click", event => {
        document.querySelectorAll(".ticket-filter[open]").forEach(filter => {
            if (!filter.contains(event.target)) filter.open = false;
        });
    });
    elements.openHyperdrive.addEventListener("click", () => elements.hyperdriveDialog.showModal());
    elements.copyHyperdriveImage?.addEventListener("click", copyHyperdriveImage);
    elements.generateShiftReport.addEventListener("click", generateShiftReport);
    elements.copyShiftReport.addEventListener("click", copyShiftReportImage);
    elements.redtagMonth.addEventListener("change", () => {
        renderRedtagDayOptions();
        loadDashboard();
    });
    elements.redtagDay.addEventListener("change", () => {
        renderMetrics();
        renderRedtags();
        renderTechnicians();
    });
    elements.toggleTechnicianPerformance.addEventListener("click", toggleTechnicianPerformance);
    elements.technicianPerformanceMonth.addEventListener("change", loadTechnicianPerformance);
    elements.technicianPerformanceDay.addEventListener("change", renderTechnicianClosureChart);
    document.addEventListener("keydown", event => {
        if (event.key === "Escape" && elements.breakdownOrderDialog.open) {
            elements.breakdownOrderDialog.close();
        }
        if (event.key === "Escape" && elements.shiftReportDialog.open && !state.shiftReportLoading) {
            elements.shiftReportDialog.close();
        }
        if (event.key === "Escape" && elements.hyperdriveDialog.open) {
            elements.hyperdriveDialog.close();
        }
    });
    document.querySelector("#sapSearch").addEventListener("input", event => {
        state.query = event.target.value.trim().toLocaleLowerCase("es");
        renderSap();
    });
    document.querySelectorAll("[data-sap-sort]").forEach(button => button.addEventListener("click", () => {
        const key = button.dataset.sapSort;
        state.sapSort = state.sapSort.key === key
            ? { key, direction: state.sapSort.direction === "asc" ? "desc" : "asc" }
            : { key, direction: ["work", "downtime"].includes(key) ? "desc" : "asc" };
        renderSap();
    }));
    document.querySelector("#openShifts").addEventListener("click", openAdministration);
    document.querySelectorAll(".close-dialog").forEach(button => button.addEventListener("click", () => button.closest("dialog").close()));
    elements.shiftReportDialog.querySelectorAll(".close-dialog").forEach(button => {
        button.addEventListener("click", () => elements.shiftReportDialog.close());
    });
    elements.shiftReportDialog.addEventListener("cancel", event => {
        event.preventDefault();
        if (!state.shiftReportLoading) elements.shiftReportDialog.close();
    });
    document.querySelector("#shiftForm").addEventListener("submit", saveShifts);
    document.querySelector("#technicianForm").addEventListener("submit", saveTechnician);
    document.querySelector("#scheduleUploadForm").addEventListener("submit", uploadOperationalSchedule);
    document.querySelector("#adminForm").addEventListener("submit", authenticateAdmin);
    document.querySelector("#adminLogout").addEventListener("click", logoutAdmin);
}

/** Valida el estado de sesión antes de mostrar la administración. */
async function openAdministration() {
    try {
        const response = await fetch("/api/admin/status");
        const status = await response.json();
        if (status.authenticated) {
            openShiftEditor();
            return;
        }
        const form = document.querySelector("#adminForm");
        form.reset();
        form.dataset.mode = status.configured ? "login" : "setup";
        form.querySelector("[name='username']").value = status.allowed_username;
        document.querySelector("#adminDialogTitle").textContent = status.configured ? "Administración de turnos" : "Configurar administración";
        document.querySelector("#adminDialogCopy").textContent = status.configured
            ? "Ingrese usuario y contraseña para modificar turnos o técnicos."
            : "Primer acceso: establezca la contraseña del único usuario autorizado. Solo se guardará su hash.";
        document.querySelector("#adminDialog").showModal();
    } catch (error) { showToast("No fue posible validar el acceso administrativo.", true); }
}

/** Renderiza y abre el editor protegido de turnos y técnicos. */
function openShiftEditor() {
    renderShiftEditor();
    renderTechnicianEditor();
    document.querySelector("#shiftsDialog").showModal();
}

/** Configura o autentica al administrador según el modo del formulario. */
async function authenticateAdmin(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const endpoint = form.dataset.mode === "setup" ? "/api/admin/setup" : "/api/admin/login";
    try {
        await postJson(endpoint, Object.fromEntries(new FormData(form)));
        form.reset();
        document.querySelector("#adminDialog").close();
        openShiftEditor();
    } catch (error) { showToast(error.message, true); }
}

/** Cierra la sesión administrativa y oculta el editor protegido. */
async function logoutAdmin() {
    try {
        await postJson("/api/admin/logout", {});
        document.querySelector("#shiftsDialog").close();
        showToast("Sesión administrativa cerrada.");
    } catch (error) { showToast(error.message, true); }
}

/** Solicita todos los datos de la fecha y mes seleccionados a Flask. */
async function loadDashboard(forceRefresh = false, renderDashboard = true, refreshAps = false) {
    document.body.classList.add("loading");
    try {
        const redtagPeriod = elements.redtagMonth.value;
        const query = new URLSearchParams({date: elements.date.value, redtag_month: redtagPeriod});
        if (forceRefresh) query.set("refresh", "1");
        if (refreshAps) query.set("refresh_aps", "1");
        const response = await fetch(`/api/dashboard?${query}`, { cache: "no-store" });
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.error || "No fue posible cargar el dashboard.");
        if (renderDashboard) {
            state.data = payload;
            renderAll();
        }
        return payload;
    } catch (error) {
        showToast(error.message, true);
        elements.sourceStrip.className = "source-strip warning";
        elements.sourceTitle.textContent = "Fuentes no disponibles";
        elements.sourceDetail.textContent = error.message;
        elements.sourceDetail.title = error.message;
        return null;
    } finally {
        document.body.classList.remove("loading");
    }
}

/** Actualiza todas las secciones después de recibir una respuesta de la API. */
function renderAll() {
    renderSource();
    renderSapPalette();
    renderPalette();
    renderMetrics();
    renderBreakdowns();
    renderHyperdrive();
    renderSap();
    renderRedtags();
    renderOtherRedtags();
    renderRedtagAssignments();
    renderTechnicians();
    renderShiftSummary();
    renderTechnicianPerformanceMonths();
    window.lucide?.createIcons();
}

/** Abre el detalle de cierres por técnico sin alterar los filtros principales. */
async function toggleTechnicianPerformance() {
    const opening = !elements.technicianPerformanceChart.open;
    if (opening) elements.technicianPerformanceChart.showModal();
    else elements.technicianPerformanceChart.close();
    elements.toggleTechnicianPerformance.setAttribute("aria-expanded", String(opening));
    elements.toggleTechnicianPerformance.querySelector("[data-lucide]").dataset.lucide = opening ? "chevron-up" : "chevron-down";
    window.lucide?.createIcons();
    if (opening) {
        if (!state.technicianPerformanceData) await loadTechnicianPerformance();
    }
}

/** Copia las opciones de mes REDTAG a los filtros independientes del gráfico. */
function renderTechnicianPerformanceMonths() {
    const selectedValue = elements.technicianPerformanceMonth.value || elements.redtagMonth.value;
    elements.technicianPerformanceMonth.innerHTML = elements.redtagMonth.innerHTML;
    elements.technicianPerformanceMonth.value = selectedValue;
    renderTechnicianPerformanceDays();
}

/** Genera el filtro de día del gráfico para el mes elegido sin tocar REDTAG general. */
function renderTechnicianPerformanceDays() {
    const previousValue = elements.technicianPerformanceDay.value;
    const selectedMonth = elements.technicianPerformanceMonth.value;
    if (!/^\d{4}-\d{2}$/.test(selectedMonth)) return;
    const [year, month] = selectedMonth.split("-").map(Number);
    const days = new Date(year, month, 0).getDate();
    elements.technicianPerformanceDay.innerHTML = '<option value="">Todos los días</option>'
        + Array.from({ length: days }, (_, index) => {
            const day = String(index + 1).padStart(2, "0");
            return `<option value="${day}">${day}</option>`;
        }).join("");
    elements.technicianPerformanceDay.value = previousValue && Number(previousValue) <= days ? previousValue : "";
}

/** Consulta cierres mensuales para el gráfico sin modificar el estado del dashboard. */
async function loadTechnicianPerformance() {
    renderTechnicianPerformanceDays();
    const month = elements.technicianPerformanceMonth.value;
    const response = await fetch(`/api/dashboard?${new URLSearchParams({ date: elements.date.value, redtag_month: month })}`, { cache: "no-store" });
    const payload = await response.json();
    if (!response.ok) {
        showToast(payload.error || "No fue posible cargar los cierres por técnico.", true);
        return;
    }
    state.technicianPerformanceData = payload;
    renderTechnicianClosureChart();
}

/** Dibuja los cierres REDTAG por técnico con el patrón visual del Breakdown mensual. */
function renderTechnicianClosureChart() {
    const data = state.technicianPerformanceData;
    if (!data) return;
    const selectedDay = elements.technicianPerformanceDay.value;
    const closures = [...(data.redtags || []), ...(data.other_redtags || [])]
        .filter(redtag => !selectedDay || redtag.closed_at.slice(8, 10) === selectedDay);
    const counts = closures.reduce((total, redtag) => {
        const technician = redtag.technician || redtag.user_close || "Sin técnico";
        total[technician] = (total[technician] || 0) + 1;
        return total;
    }, {});
    const entries = Object.entries(counts).sort((first, second) => second[1] - first[1] || first[0].localeCompare(second[0], "es"));
    const maximum = Math.max(...entries.map(([, count]) => count), 1);
    elements.technicianPerformanceDetail.textContent = `${closures.length} cierre${closures.length === 1 ? "" : "s"} REDTAG · ${elements.technicianPerformanceMonth.value}${selectedDay ? ` · día ${selectedDay}` : ""}`;
    if (entries.length) {
        const hasManyTechnicians = entries.length > 8;
        const width = Math.max(1060, entries.length * (hasManyTechnicians ? 46 : 125));
        const height = hasManyTechnicians ? 540 : 460;
        const padding = { left: 64, right: 36, top: 38, bottom: hasManyTechnicians ? 190 : 150 };
        const labelY = height - padding.bottom + 28;
        const labelAngle = hasManyTechnicians ? -90 : -40;
        const labelAnchor = hasManyTechnicians ? "start" : "end";
        const chartWidth = width - padding.left - padding.right;
        const chartHeight = height - padding.top - padding.bottom;
        const x = index => padding.left + index * chartWidth / Math.max(entries.length - 1, 1);
        const y = count => padding.top + chartHeight - count / maximum * chartHeight;
        const grid = [0, .5, 1].map(ratio => `<line x1="${padding.left}" y1="${y(maximum * ratio)}" x2="${width - padding.right}" y2="${y(maximum * ratio)}" class="xy-grid"/><text x="${padding.left - 8}" y="${y(maximum * ratio) + 4}" class="xy-y-label">${formatNumber(maximum * ratio)}</text>`).join("");
        const points = entries.map(([, count], index) => `${x(index)},${y(count)}`).join(" ");
        const markers = entries.map(([technician, count], index) => `<g class="monthly-breakdown-point" data-tooltip="${escapeHtml(`${technician} · ${count} cierre${count === 1 ? "" : "s"}`)}"><circle cx="${x(index)}" cy="${y(count)}" r="5"/><text x="${x(index)}" y="${y(count) - 12}" class="offender-value">${count}</text><text x="${x(index)}" y="${labelY}" text-anchor="${labelAnchor}" class="xy-x-label technician-chart-label" transform="rotate(${labelAngle} ${x(index)} ${labelY})">${escapeHtml(technician)}</text></g>`).join("");
        elements.technicianClosureChart.innerHTML = `<div class="xy-tooltip" role="status" aria-live="polite"></div><svg class="monthly-breakdown-xy technician-performance-xy" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="img" aria-label="Cierres REDTAG por técnico"><defs><filter id="technicianChartShadow" x="-20%" y="-20%" width="140%" height="150%"><feDropShadow dx="0" dy="4" stdDeviation="3" flood-color="#0f4c81" flood-opacity=".28"/></filter></defs>${grid}<polyline points="${points}" class="monthly-breakdown-line" filter="url(#technicianChartShadow)"/>${markers}</svg>`;
        const tooltip = elements.technicianClosureChart.querySelector(".xy-tooltip");
        elements.technicianClosureChart.querySelectorAll(".monthly-breakdown-point").forEach(point => {
            point.addEventListener("mouseenter", () => { tooltip.textContent = point.dataset.tooltip; tooltip.classList.add("visible"); });
            point.addEventListener("mouseleave", () => tooltip.classList.remove("visible"));
        });
    } else {
        elements.technicianClosureChart.innerHTML = "";
    }
    elements.technicianClosureEmpty.hidden = entries.length > 0;
}

/** Informa si SAP, OEE y REDTAG entregaron datos o presentan advertencias. */
function renderSource() {
    const oee = state.data.sources.oee;
    const redtag = state.data.sources.redtag;
    const assignments = state.data.sources.redtag_assignments;
    const available = source => source.status === "ok" || source.status === "local";
    elements.sourceStrip.className = `source-strip ${[oee, redtag, assignments].every(available) ? "ready" : "warning"}`;
    elements.sourceTitle.textContent = "Estado de fuentes";
    const sourceText = source => `${available(source) ? "" : "No disponible o incompleta: "}${source.detail}`;
    const sourceDetail = `OEE: ${sourceText(oee)} · REDTAG cierres: ${sourceText(redtag)} · Asignaciones: ${sourceText(assignments)}`;
    elements.sourceDetail.textContent = sourceDetail;
    elements.sourceDetail.title = sourceDetail;
}

/** Construye los botones de turno configurables usados por REDTAG. */
function renderPalette() {
    const buttons = [{ name: "all", label: "Todos", color: "#17202a" }, ...state.data.shifts.map(shift => ({ ...shift, label: shiftLabel(shift.name) }))];
    elements.palette.innerHTML = buttons.map(shift => `
        <button class="shift-chip ${shift.name === "all" ? "all" : ""} ${state.activeRedtagShift === shift.name ? "active" : ""}"
                style="--shift-color:${safeColor(shift.color)}" data-shift="${escapeHtml(shift.name)}">
            ${escapeHtml(shift.label)}
        </button>`).join("");
    elements.palette.querySelectorAll("button").forEach(button => button.addEventListener("click", () => {
        state.activeRedtagShift = button.dataset.shift;
        renderPalette(); renderMetrics(); renderRedtags(); renderTechnicians(); renderShiftSummary();
    }));
}

/** Construye el selector de los tres horarios fijos de las órdenes SAP. */
function renderSapPalette() {
    const shifts = [
        {name: "all", label: "Todos"},
        {name: "Noche", label: "Noche · T1 · 23–07"},
        {name: "Mañana", label: "Mañana · T2 · 07–15"},
        {name: "Tarde", label: "Tarde · T3 · 15–23"},
    ];
    elements.sapPalette.innerHTML = shifts.map(shift => `
        <button class="shift-chip all ${state.activeSapShift === shift.name ? "active" : ""}" data-shift="${shift.name}">
            ${shift.label}
        </button>`).join("");
    elements.sapPalette.querySelectorAll("button").forEach(button => button.addEventListener("click", () => {
        state.activeSapShift = button.dataset.shift;
        state.sapSort = { key: "downtime", direction: "desc" };
        renderSapPalette(); renderMetrics(); renderBreakdowns(); renderSap();
    }));
}

/** Aplica el horario SAP y el texto del buscador a las órdenes. */
function filteredSap() {
    return state.data.sap_orders.filter(order => {
        const matchesShift = state.activeSapShift === "all" || order.sap_shift === state.activeSapShift;
        const searchable = `${order.equipment} ${order.area} ${order.description} ${order.sap_order}`.toLocaleLowerCase("es");
        return matchesShift && searchable.includes(state.query);
    });
}

/** Limita los cierres REDTAG por turno y, opcionalmente, por día de cierre. */
function filteredRedtags() {
    const selectedDay = elements.redtagDay.value;
    return state.data.redtags.filter(redtag =>
        (state.activeRedtagShift === "all" || redtag.shift === state.activeRedtagShift)
        && (!selectedDay || redtag.closed_at.slice(8, 10) === selectedDay)
    );
}

/** Recalcula las tarjetas KPI según los filtros actuales. */
function renderMetrics() {
    const sap = filteredSap();
    const monthlyShiftCounts = state.data.metrics.redtags_by_shift;
    const monthlyRedtagCount = state.activeRedtagShift === "all"
        ? state.data.metrics.redtags_closed
        : monthlyShiftCounts[state.activeRedtagShift] || 0;
    const dailyRedtagCount = filteredRedtags().length;
    const technicianClosures = filteredTechnicianClosures();
    const activeTechnicians = Object.values(technicianClosures).filter(count => count > 0);
    const redtagAvailable = state.data.sources?.redtag?.status !== "unavailable";
    document.querySelector("#sapCount").textContent = sap.length.toLocaleString("es-CL");
    document.querySelector("#sapWork").textContent = formatNumber(sap.reduce((total, order) => total + Number(order.work || 0), 0) * 60);
    document.querySelector("#downtime").textContent = formatNumber(sap.reduce((total, order) => total + Number(order.downtime || 0), 0));
    document.querySelector("#sapCountLabel").textContent = "Órdenes correctivas";
    document.querySelector("#sapCountDetail").textContent = "Registros SAP diarios";
    document.querySelector("#sapWorkDetail").textContent = "Minutos de trabajo acumulados";
    document.querySelector("#downtimeDetail").textContent = "Minutos Maquina Detenida diario";
    renderShiftPerformance();
    document.querySelector("#redtagCount").textContent = redtagAvailable ? monthlyRedtagCount.toLocaleString("es-CL") : "N/D";
    document.querySelector("#redtagDailyCount").textContent = redtagAvailable ? dailyRedtagCount.toLocaleString("es-CL") : "N/D";
    document.querySelector("#technicianCount").textContent = redtagAvailable ? activeTechnicians.length.toLocaleString("es-CL") : "N/D";
    const openShiftCounts = state.data.metrics.redtags_open_by_shift || {};
    const openRedtagCount = state.activeRedtagShift === "all"
        ? state.data.metrics.redtags_open
        : openShiftCounts[state.activeRedtagShift] || 0;
    document.querySelector("#redtagShiftCloseRate").textContent = redtagAvailable ? openRedtagCount.toLocaleString("es-CL") : "N/D";
    document.querySelector("#redtagAssignmentDetail").textContent = state.activeRedtagShift === "all"
        ? "abiertas sin aviso ni orden SAP"
        : `abiertas sin aviso ni orden SAP · ${shiftLabel(state.activeRedtagShift)}`;
}

/** Selecciona y dibuja los períodos OEE diario y mensual. */
function renderBreakdowns() {
    const breakdown = state.data.oee_breakdown;
    const selectedPeriod = breakdown.daily_by_shift[state.activeSapShift];
    const shiftLabel = state.activeSapShift === "all" ? "Todos los turnos" : `Turno ${state.activeSapShift}`;
    renderOffenderMonthOptions();
    const offenderPeriod = selectedBreakdownOffenderPeriod(breakdown);
    document.querySelector("#shiftBreakdownTitle").textContent = `Breakdown diario · ${shiftLabel}`;
    document.querySelector("#monthlyBreakdownTitle").textContent = `Breakdown mensual Área Build · ${breakdown.month || state.data.date.slice(0, 7)}`;
    renderBreakdownPeriod(elements.shiftBreakdownBars, selectedPeriod, document.querySelector("#shiftBreakdownTotal"), true);
    renderMonthlyBreakdownChart(breakdown.monthly, breakdown.month, document.querySelector("#monthlyBreakdownTotal"));
    renderBreakdownObjective(breakdown);
    renderBreakdownOffenders(offenderPeriod.period, offenderPeriod.label, {
        title: document.querySelector("#offendersTitle"),
        total: document.querySelector("#offendersTotal"),
        container: elements.offendersChart,
        groupBy: row => row.reason || "Sin subsistema",
        label: "Mayores ofensores",
        detail: station => `${formatNumber(station.frequency)} eventos · ${station.machines.size} máquina${station.machines.size === 1 ? "" : "s"}`,
    });
    renderMachineOffenderFilter();
    renderBreakdownOffenders(offenderPeriod.period, offenderPeriod.label, {
        title: document.querySelector("#machineOffendersTitle"),
        total: document.querySelector("#machineOffendersTotal"),
        container: elements.machineOffendersChart,
        groupBy: row => machineCode(row.machine) || "Sin máquina",
        label: "Máquinas con mayor tiempo",
        selectedNames: state.apsMachineSelection,
        selectableCount: (state.data.aps_machines || []).length,
        detail: station => {
            const topEvent = [...station.events].sort((left, right) => right.minutes - left.minutes)[0];
            return topEvent
                ? `Mayor ofensor: ${topEvent.reason} · ${formatMinutes(topEvent.minutes)} min`
                : "Sin ofensor APS asociado";
        },
    });
    renderAnnualSubsystemTrend();
}

/** Obtiene el período que alimenta los rankings de ofensores y máquinas. */
function selectedBreakdownOffenderPeriod(breakdown) {
    const selectedMonth = state.offenderMonth || breakdown.month;
    const monthly = (state.data.oee_breakdown_history || []).find(item => item.selected_month === selectedMonth);
    if (monthly) return { period: monthly, label: `Mes · ${monthLabel(selectedMonth)}` };
    const shiftLabel = state.activeSapShift === "all" ? "Todos los turnos" : `Turno ${state.activeSapShift}`;
    return { period: breakdown.daily_by_shift[state.activeSapShift], label: `Día · ${shiftLabel}` };
}

function renderOffenderMonthOptions() {
    const months = state.data.oee_breakdown_history || [];
    const currentMonth = state.data.oee_breakdown?.month || state.data.date.slice(0, 7);
    if (!state.offenderMonth || !months.some(item => item.selected_month === state.offenderMonth)) state.offenderMonth = currentMonth;
    elements.offenderMonth.innerHTML = months.map(item => `<option value="${escapeHtml(item.selected_month)}">${escapeHtml(monthLabel(item.selected_month))}</option>`).join("");
    elements.offenderMonth.value = state.offenderMonth;
}

/** Consolida los minutos APS por subsistema y mes del año disponible en SQLite. */
function renderAnnualSubsystemTrend() {
    if (!elements.annualSubsystemChart) return;
    const history = state.data.oee_breakdown_history || [];
    const subsystems = [...new Set(history.flatMap(month => month.top_reasons || []).map(row => row.reason || "Sin subsistema"))]
        .sort((left, right) => left.localeCompare(right, "es", { sensitivity: "base" }));
    state.annualSubsystems = state.annualSubsystems.filter(subsystem => subsystems.includes(subsystem));
    renderAnnualTicketOptions(elements.annualSubsystemsOptions, elements.annualSubsystemsSummary, subsystems, state.annualSubsystems, "Subsistemas", value => value);

    const machines = [...new Set(history.flatMap(month => month.top_reasons || []).map(row => machineCode(row.machine)).filter(Boolean))]
        .sort((left, right) => left.localeCompare(right, "es", { numeric: true }));
    const availableMonths = history.map(item => item.selected_month).filter(Boolean);
    state.annualMachines = state.annualMachines.filter(machine => machines.includes(machine));
    state.annualMonths = state.annualMonths.filter(month => availableMonths.includes(month));
    renderAnnualTicketOptions(elements.annualMachinesOptions, elements.annualMachinesSummary, machines, state.annualMachines, "Máquinas", value => value);
    renderAnnualTicketOptions(elements.annualMonthsOptions, elements.annualMonthsSummary, availableMonths, state.annualMonths, "Meses", monthLabel);
    const months = history.filter(item => item.selected_month && (!state.annualMonths.length || state.annualMonths.includes(item.selected_month)));
    const selectedRows = months.flatMap(month => (month.top_reasons || [])
        .filter(row => (!state.annualSubsystems.length || state.annualSubsystems.includes(row.reason || "Sin subsistema"))
            && (!state.annualMachines.length || state.annualMachines.includes(machineCode(row.machine)))));
    const hasNativeLoss = selectedRows.length > 0 && selectedRows.every(row => Number.isFinite(Number(row.lost_production)));
    const series = months.map(month => ({
        month: month.selected_month,
        minutes: (month.top_reasons || [])
            .filter(row => (!state.annualSubsystems.length || state.annualSubsystems.includes(row.reason || "Sin subsistema"))
                && (!state.annualMachines.length || state.annualMachines.includes(machineCode(row.machine))))
            .reduce((total, row) => total + Number(row.minutes || 0), 0),
    }));
    const total = series.reduce((sum, item) => sum + item.minutes, 0);
    document.querySelector("#annualSubsystemTotal").textContent = `${formatMinutes(total)} min`;
    if (elements.annualMachineBreakdownChart) {
        renderBreakdownOffenders({ top_reasons: selectedRows }, "selección anual", {
            title: elements.annualMachineBreakdownTitle,
            total: elements.annualMachineBreakdownTotal,
            container: elements.annualMachineBreakdownChart,
            groupBy: row => machineCode(row.machine) || "Sin máquina",
            label: "Máquinas por subsistema",
            showAll: true,
            formatTotal: formatMinutes,
            detail: station => `${formatNumber(station.frequency)} eventos APS`,
        });
    }
    const tiresPerMinute = Number(state.data.production_loss_estimate?.tires_per_minute || 0);
    const estimatedTires = Math.round(hasNativeLoss
        ? selectedRows.reduce((sum, row) => sum + Number(row.lost_production), 0)
        : total * tiresPerMinute);
    const tireUnitCostUsd = Number(state.data.production_loss_estimate?.tire_unit_cost_usd || 0);
    const estimatedCostUsd = estimatedTires * tireUnitCostUsd;
    if (elements.annualTiresEstimate) {
        elements.annualTiresEstimate.textContent = hasNativeLoss
            ? `${estimatedTires.toLocaleString("es-CL")} neumáticos perdidos APS`
            : tiresPerMinute > 0
            ? `≈ ${estimatedTires.toLocaleString("es-CL")} neumáticos perdidos estimados`
            : "Estimación de neumáticos no disponible";
        elements.annualTiresEstimate.title = hasNativeLoss
            ? "Lost Production Units calculado por APS."
            : state.data.production_loss_estimate?.source || "";
    }
    if (elements.annualCostEstimate) {
        elements.annualCostEstimate.textContent = tireUnitCostUsd > 0
            ? `Impacto estimado: ${formatUsd(estimatedCostUsd)} USD`
            : "Costo estimado no disponible";
    }
    if (elements.annualTiresEstimateSource) {
        const estimate = state.data.production_loss_estimate || {};
        elements.annualTiresEstimateSource.textContent = hasNativeLoss
            ? "Base: Lost Production Units calculado por APS"
            : tiresPerMinute > 0
            ? `Base: ${estimate.source} · CT efectivo ${formatNumber(estimate.cycle_time_seconds)} s`
            : "Sin muestra APS de cycle time disponible";
    }
    if (!series.length || !series.some(item => item.minutes > 0)) {
        elements.annualSubsystemChart.innerHTML = `<div class="chart-empty">Sin minutos APS para los subsistemas seleccionados.</div>`;
        return;
    }
    const width = 1000;
    const height = 155;
    const padding = { left: 42, right: 16, top: 14, bottom: 28 };
    const maximum = Math.max(...series.map(item => item.minutes), 1);
    const chartWidth = width - padding.left - padding.right;
    const chartHeight = height - padding.top - padding.bottom;
    const x = index => padding.left + index * chartWidth / Math.max(series.length - 1, 1);
    const y = minutes => padding.top + chartHeight - minutes / maximum * chartHeight;
    const grid = [0, .5, 1].map(ratio => `<line x1="${padding.left}" y1="${y(maximum * ratio)}" x2="${width - padding.right}" y2="${y(maximum * ratio)}" class="xy-grid"/><text x="${padding.left - 8}" y="${y(maximum * ratio) + 4}" class="xy-y-label">${formatMinutes(maximum * ratio)}</text>`).join("");
    const points = series.map((item, index) => `${x(index)},${y(item.minutes)}`).join(" ");
    const labels = series.map((item, index) => `<text x="${x(index)}" y="${height - padding.bottom + 14}" text-anchor="middle" class="xy-x-label">${escapeHtml(monthLabel(item.month))}</text>`).join("");
    const markers = series.map((item, index) => `<g class="monthly-breakdown-point" data-tooltip="${escapeHtml(`${monthLabel(item.month)} · ${formatMinutes(item.minutes)} min`)}"><circle cx="${x(index)}" cy="${y(item.minutes)}" r="3.5"/><text x="${x(index)}" y="${y(item.minutes) - 7}" class="offender-value">${formatMinutes(item.minutes)}</text></g>`).join("");
    elements.annualSubsystemChart.innerHTML = `<div class="xy-tooltip" role="status" aria-live="polite"></div><svg class="monthly-breakdown-xy" viewBox="0 0 ${width} ${height}" role="img" aria-label="Acumulado mensual APS por subsistema">${grid}<polyline points="${points}" class="monthly-breakdown-line"/>${markers}${labels}</svg>`;
    const tooltip = elements.annualSubsystemChart.querySelector(".xy-tooltip");
    elements.annualSubsystemChart.querySelectorAll(".monthly-breakdown-point").forEach(point => {
        point.addEventListener("mouseenter", () => { tooltip.textContent = point.dataset.tooltip; tooltip.classList.add("visible"); });
        point.addEventListener("mouseleave", () => tooltip.classList.remove("visible"));
    });
}

function renderAnnualTicketOptions(container, summary, values, selectedValues, label, format) {
    if (!container || !summary) return;
    const allLabel = label === "Máquinas" ? "Todas" : "Todos";
    const selectedLabel = selectedValues.map(format).join(", ");
    summary.textContent = selectedLabel || allLabel;
    summary.title = selectedLabel || allLabel;
    container.innerHTML = `<label class="ticket-filter-all"><input type="checkbox" value="__all__" ${selectedValues.length ? "" : "checked"}> ${allLabel}</label>${values.map(value => `<label><input type="checkbox" value="${escapeHtml(value)}" ${selectedValues.includes(value) ? "checked" : ""}> ${escapeHtml(format(value))}</label>`).join("")}`;
}

function renderMachineOffenderFilter() {
    const machines = state.data.aps_machines || [];
    state.apsMachineSelection = state.apsMachineSelection.filter(machine => machines.includes(machine));
    renderAnnualTicketOptions(elements.machineOffendersOptions, elements.machineOffendersSummary, machines, state.apsMachineSelection, "Máquinas", value => value);
}

function updateMachineOffenderFilter(event) {
    const checkbox = event.target;
    if (!(checkbox instanceof HTMLInputElement)) return;
    const container = checkbox.closest(".ticket-filter-options");
    if (!container) return;
    state.apsMachineSelection = checkbox.value === "__all__" ? []
        : [...container.querySelectorAll("input:not([value='__all__']):checked")].map(input => input.value);
    renderBreakdowns();
}

function updateAnnualTicketFilter(event, stateKey) {
    const checkbox = event.target;
    if (!(checkbox instanceof HTMLInputElement)) return;
    const container = checkbox.closest(".ticket-filter-options");
    if (!container) return;
    if (checkbox.value === "__all__") {
        state[stateKey] = [];
    } else {
        state[stateKey] = [...container.querySelectorAll("input:not([value='__all__']):checked")].map(input => input.value);
    }
    renderAnnualSubsystemTrend();
}

/** Dibuja la evolución del porcentaje de Breakdown mensual disponible en APS. */
function renderMonthlyBreakdownChart(period, selectedMonth, totalElement) {
    const container = elements.monthlyBreakdownBars;
    if (!period?.minutes) {
        totalElement.textContent = "Sin valor";
        container.innerHTML = `<div class="chart-empty">Sin datos OEE para el mes seleccionado.</div>`;
        return;
    }
    totalElement.textContent = `${formatPercent(period.percent)}% BD · ${formatNumber(period.minutes)} min · Prod ${Number(period.total_product_count || 0).toLocaleString("es-CL")}`;
    const currentMonth = selectedMonth || state.data.date.slice(0, 7);
    const months = (state.data.oee_breakdown_history || []).filter(item => Number(item.minutes) > 0);
    const currentIndex = months.findIndex(item => item.selected_month === currentMonth);
    const currentPeriod = { ...period, selected_month: currentMonth };
    if (currentIndex >= 0) months[currentIndex] = currentPeriod;
    else months.push(currentPeriod);
    months.sort((first, second) => first.selected_month.localeCompare(second.selected_month));
    if (!months.length) {
        container.innerHTML = `<div class="chart-empty">Sin histórico mensual disponible.</div>`;
        return;
    }
    const width = 700;
    const height = 255;
    const padding = { left: 48, right: 25, top: 26, bottom: 42 };
    const maximum = Math.max(...months.map(item => Number(item.percent)), 1);
    const chartWidth = width - padding.left - padding.right;
    const chartHeight = height - padding.top - padding.bottom;
    const x = index => padding.left + index * chartWidth / Math.max(months.length - 1, 1);
    const y = percent => padding.top + chartHeight - Number(percent) / maximum * chartHeight;
    const grid = [0, .25, .5, .75, 1].map(ratio => {
        const value = maximum * ratio;
        const position = y(value);
        return `<line x1="${padding.left}" y1="${position}" x2="${width - padding.right}" y2="${position}" class="xy-grid"/><text x="${padding.left - 8}" y="${position + 4}" class="xy-y-label">${formatPercent(value)}%</text>`;
    }).join("");
    const points = months.map((item, index) => `${x(index)},${y(item.percent)}`).join(" ");
    const area = `${padding.left},${height - padding.bottom} ${points} ${x(months.length - 1)},${height - padding.bottom}`;
    const labels = months.map((item, index) => `<text x="${x(index)}" y="${height - padding.bottom + 20}" text-anchor="middle" class="xy-x-label">${escapeHtml(monthLabel(item.selected_month))}</text>`).join("");
    const markers = months.map((item, index) => {
        const selected = item.selected_month === currentMonth ? "selected" : "";
        const detail = `${monthLabel(item.selected_month)} · ${formatPercent(item.percent)}% BD · ${formatNumber(item.minutes)} min`;
        return `<g class="monthly-breakdown-point ${selected}" data-tooltip="${escapeHtml(detail)}" role="button" tabindex="0" aria-label="Ver detalle de ${escapeHtml(monthLabel(item.selected_month))}"><circle cx="${x(index)}" cy="${y(item.percent)}" r="6"/><text x="${x(index)}" y="${y(item.percent) - 11}" class="offender-value">${formatPercent(item.percent)}%</text></g>`;
    }).join("");
    container.innerHTML = `<div class="xy-tooltip" role="status" aria-live="polite"></div><svg class="monthly-breakdown-xy" viewBox="0 0 ${width} ${height}" role="img" aria-label="Tendencia mensual de porcentaje Breakdown"><text x="${padding.left}" y="14" class="xy-axis-title">Porcentaje Breakdown</text>${grid}<polygon points="${area}" class="monthly-breakdown-area"/><polyline points="${points}" class="monthly-breakdown-line"/>${markers}${labels}</svg>`;
    const tooltip = container.querySelector(".xy-tooltip");
    container.querySelectorAll(".monthly-breakdown-point").forEach((point, index) => {
        const item = months[index];
        const showTooltip = () => { tooltip.textContent = point.dataset.tooltip; tooltip.classList.add("visible"); };
        point.addEventListener("mouseenter", showTooltip);
        point.addEventListener("mouseleave", () => tooltip.classList.remove("visible"));
        point.addEventListener("click", () => openChartDetail({
            eyebrow: "OEE · MES",
            title: monthLabel(item.selected_month),
            value: `${formatPercent(item.percent)}% BD`,
            summary: `${formatNumber(item.minutes)} min de Breakdown`,
            details: [
                ["Eventos", `${formatNumber(item.frequency || 0)} eventos`],
                ["Producción", Number(item.total_product_count || 0).toLocaleString("es-CL")],
            ],
        }));
        point.addEventListener("keydown", event => {
            if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                point.click();
            }
        });
    });
}

function selectBreakdownStations(stations, selectedNames = [], selectableCount = 0) {
    if (!selectedNames.length || (selectableCount > 0 && selectedNames.length === selectableCount)) {
        return stations.slice(0, 8);
    }
    return stations.filter(station => selectedNames.includes(station.name));
}

/** Agrupa los cobros APS por la dimensión indicada y ordena por minutos. */
function renderBreakdownOffenders(period, shiftLabel, options) {
    const { title, total, container, groupBy, label, detail, selectedNames, selectableCount, showAll, formatTotal = formatNumber } = options;
    title.textContent = `${label} · ${shiftLabel}`;
    if (!period?.top_reasons?.length) {
        total.textContent = "Sin datos";
        container.innerHTML = `<div class="chart-empty">Sin cobros APS para el período seleccionado.</div>`;
        return;
    }
    const grouped = Object.values(period.top_reasons.reduce((groups, row) => {
        const name = groupBy(row);
        const station = groups[name] ||= { name, minutes: 0, frequency: 0, reasons: 0, machines: new Set(), events: [] };
        station.minutes += Number(row.minutes || 0);
        station.frequency += Number(row.frequency || 0);
        station.reasons += 1;
        station.machines.add(machineCode(row.machine) || "Sin máquina");
        const reason = row.reason || "Sin detalle";
        const machine = machineCode(row.machine) || "Sin máquina";
        const event = station.events.find(item => item.reason === reason && item.machine === machine);
        if (event) {
            event.frequency += Number(row.frequency || 0);
            event.minutes += Number(row.minutes || 0);
        } else {
            station.events.push({ machine, reason, frequency: Number(row.frequency || 0), minutes: Number(row.minutes || 0) });
        }
        return groups;
    }, {})).sort((first, second) => second.minutes - first.minutes);
    const stations = showAll ? grouped : selectBreakdownStations(grouped, selectedNames, selectableCount);
    if (!stations.length) {
        total.textContent = "0 min";
        container.innerHTML = `<div class="chart-empty">Sin cobros APS para las máquinas seleccionadas.</div>`;
        return;
    }
    const maximum = Math.max(...stations.map(station => station.minutes), 1);
    total.textContent = `${formatTotal(stations.reduce((sum, station) => sum + station.minutes, 0))} min`;
    const width = stations.length > 8 ? Math.max(700, stations.length * 80 + 73) : 700;
    const height = 320;
    const padding = { left: 48, right: 25, top: 14, bottom: 100 };
    const chartWidth = width - padding.left - padding.right;
    const chartHeight = height - padding.top - padding.bottom;
    const slotWidth = chartWidth / stations.length;
    const x = index => padding.left + (index + .5) * slotWidth;
    const y = minutes => padding.top + chartHeight - minutes / maximum * chartHeight;
    const grid = [0, .25, .5, .75, 1].map(ratio => {
        const minutes = maximum * ratio;
        const position = y(minutes);
        return `<line x1="${padding.left}" y1="${position}" x2="${width - padding.right}" y2="${position}" class="xy-grid"/><text x="${padding.left - 8}" y="${position + 4}" class="xy-y-label">${formatNumber(minutes)}</text>`;
    }).join("");
    const barWidth = Math.min(46, chartWidth / stations.length * .62);
    const labels = stations.map((station, index) =>
        `<foreignObject x="${padding.left + index * slotWidth}" y="${height - padding.bottom + 10}" width="${slotWidth}" height="${padding.bottom - 10}" class="offender-x-label"><div xmlns="http://www.w3.org/1999/xhtml"><b>${index + 1}.</b> ${escapeHtml(station.name)}</div></foreignObject>`
    ).join("");
    const markers = stations.map((station, index) => `
        <g class="offender-point ${index === 0 ? "leading" : ""}" data-tooltip="${escapeHtml(`${station.name} · ${formatNumber(station.minutes)} min · ${detail(station)}`)}" role="button" tabindex="0" aria-label="Ver detalle de ${escapeHtml(station.name)}">
            <rect x="${x(index) - barWidth / 2}" y="${y(station.minutes)}" width="${barWidth}" height="${height - padding.bottom - y(station.minutes)}" rx="2"/>
            <text x="${x(index)}" y="${y(station.minutes) - 11}" class="offender-value">${formatNumber(station.minutes)}</text>
        </g>`).join("");
    container.innerHTML = `<div class="xy-tooltip" role="status" aria-live="polite"></div><p class="offender-axis-title">Minutos Breakdown</p><svg class="offenders-xy" ${stations.length > 8 ? `style="min-width:${width}px"` : ""} viewBox="0 0 ${width} ${height}" role="img" aria-label="${escapeHtml(label)} ordenados por minutos de Breakdown">${grid}${markers}${labels}</svg>`;
    const tooltip = container.querySelector(".xy-tooltip");
    let selectedPoint = null;
    const showTooltip = point => {
        tooltip.textContent = point.dataset.tooltip;
        tooltip.classList.add("visible");
    };
    container.querySelectorAll(".offender-point").forEach((point, index) => {
        const station = stations[index];
        point.addEventListener("mouseenter", () => showTooltip(point));
        point.addEventListener("mouseleave", () => {
            if (!selectedPoint) tooltip.classList.remove("visible");
        });
        const selectPoint = () => {
            selectedPoint?.classList.remove("selected");
            selectedPoint = selectedPoint === point ? null : point;
            if (selectedPoint) {
                selectedPoint.classList.add("selected");
                showTooltip(selectedPoint);
                openChartDetail({
                    eyebrow: label,
                    title: station.name,
                    value: `${formatNumber(station.minutes)} min`,
                    summary: `${formatNumber(station.frequency)} eventos APS asociados`,
                    details: station.events
                        .sort((first, second) => second.minutes - first.minutes)
                        .map(event => [`${event.machine} · ${event.reason}`, `${formatNumber(event.minutes)} min · ${formatNumber(event.frequency)} eventos`]),
                });
            } else {
                tooltip.classList.remove("visible");
            }
        };
        point.addEventListener("click", selectPoint);
        point.addEventListener("keydown", event => {
            if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                selectPoint();
            }
        });
    });
}

/** Presenta el detalle de un punto en un diálogo modal y bloquea la página de fondo. */
function openChartDetail({ eyebrow, title, value, summary, details }) {
    document.querySelector("#chartDetailEyebrow").textContent = eyebrow;
    document.querySelector("#chartDetailTitle").textContent = title;
    elements.chartDetailContent.innerHTML = `
        <div class="chart-detail-metric"><strong>${escapeHtml(value)}</strong><span>${escapeHtml(summary)}</span></div>
        <dl class="chart-detail-list">${details.map(([name, detail]) => `<div><dt>${escapeHtml(name)}</dt><dd>${escapeHtml(detail)}</dd></div>`).join("")}</dl>`;
    if (!elements.chartDetailDialog.open) elements.chartDetailDialog.showModal();
}

/** Muestra el objetivo fijo y el BD APS correspondiente al turno activo. */
function renderBreakdownObjective(breakdown) {
    const target = Number(state.data.breakdown_target_percent || 3.18);
    const selectedPeriod = breakdown.daily_by_shift[state.activeSapShift];
    const actual = Number(selectedPeriod?.percent || 0);
    const shiftLabel = state.activeSapShift === "all" ? "Día completo" : `Turno ${state.activeSapShift}`;
    const maximum = Math.max(target, actual, 0.01);
    const excessRatio = Math.min(Math.max((actual - target) / (target * .25), 0), 1);
    const breakdownColor = excessRatio
        ? `color-mix(in srgb, var(--green) ${100 - excessRatio * 100}%, var(--red))`
        : "var(--green)";
    const targetLabel = document.querySelector("#breakdownObjectiveValue");
    targetLabel.textContent = `Objetivo ${formatPercent(target)}%`;
    elements.breakdownObjectiveChart.innerHTML = `
        <div class="objective-bars" role="img" aria-label="Comparación entre Breakdown del día y objetivo">
            <div class="objective-bar" style="--breakdown-color:${breakdownColor}">
                <header><strong>Breakdown del día · ${escapeHtml(shiftLabel)}</strong><span>${formatPercent(actual)}%</span></header>
                <div class="objective-track"><div style="width:${Math.min(actual / maximum * 100, 100)}%"></div></div>
                <small>${formatNumber(selectedPeriod?.minutes || 0)} min perdidos · ${formatNumber(selectedPeriod?.frequency || 0)} eventos</small>
            </div>
            <div class="objective-bar target">
                <header><strong>Objetivo</strong><span>${formatPercent(target)}%</span></header>
                <div class="objective-track"><div style="width:${Math.min(target / maximum * 100, 100)}%"></div></div>
                <small>Meta configurada para Breakdown APS</small>
            </div>
        </div>
        <p class="breakdown-formula">Fórmula: BD % = minutos de Breakdown / minutos productivos programados × 100. APS entrega el porcentaje con su calendario operativo; los feriados deben estar excluidos en esa programación.</p>`;
}

/** Dibuja un período OEE y, cuando corresponde, lo compara con SAP. */
function renderBreakdownPeriod(container, period, totalElement, compareSap) {
    if (!period || (!period.minutes && !period.top_reasons.length)) {
        totalElement.textContent = "Sin valor";
        container.innerHTML = `<div class="chart-empty">Sin datos OEE para el período seleccionado.</div>`;
        return;
    }
    totalElement.textContent = `${formatPercent(period.percent)}% BD · ${formatNumber(period.minutes)} min · Prod ${Number(period.total_product_count || 0).toLocaleString("es-CL")}`;
    const maximum = Math.max(...period.top_reasons.map(row => row.minutes), 1);
    // Conserva tickets SAP individuales para evitar sumar tiempos al compararlos con APS.
    const sapByMachine = state.data.sap_orders
        .filter(order => state.activeSapShift === "all" || order.sap_shift === state.activeSapShift)
        .reduce((groups, order) => {
        const machine = order.equipment.match(/HF\d{3}/i)?.[0]?.toUpperCase() || order.equipment;
        (groups[machine] ||= []).push(order);
        return groups;
    }, {});
    container.innerHTML = `<div class="breakdown-gauge" style="--breakdown-percent:${Math.min(period.percent, 100)}%">
        <div><strong>${formatPercent(period.percent)}%</strong><span>Breakdown</span></div>
        <p><strong>${formatNumber(period.minutes)} min</strong><span>${formatNumber(period.frequency)} eventos · Prod ${Number(period.total_product_count || 0).toLocaleString("es-CL")}</span></p>
    </div>` + period.top_reasons.slice(0, 3).map((row, index) => {
        const sapOrder = (sapByMachine[row.machine] || [])
            .reduce((largest, order) => order.downtime > (largest?.downtime || 0) ? order : largest, null);
        const sapTime = sapOrder?.downtime ?? null;
        const comparison = compareSap
            ? `<div class="reason-times"><span class="${sapTime === null ? "no-sap-breakdown" : ""}"><small>Tiempo SAP</small><strong>${sapTime === null ? "Sin Breakdown SAP" : `${formatNumber(sapTime)} min`}</strong></span><span><small>Tiempo APS</small><strong>${formatNumber(row.minutes)} min</strong></span></div>`
            : `<small>${formatNumber(row.frequency)} eventos</small>`;
        return `<div class="breakdown-reason">
            <span class="rank">${index + 1}</span>
            <div><strong>${escapeHtml(row.machine)} · ${escapeHtml(row.reason)}</strong>${comparison}</div>
            <div class="reason-value"><div class="breakdown-track"><div style="width:${(row.minutes / maximum) * 100}%"></div></div></div>
        </div>`;
    }).join("");
}

/** Genera los meses válidos y bloquea los que todavía están en el futuro. */
function renderMonthOptions() {
    const selectedDate = new Date(`${elements.date.value || localIsoDate()}T12:00:00`);
    const year = selectedDate.getFullYear();
    const now = new Date();
    const previousValue = elements.redtagMonth.value;
    const defaultMonth = `${year}-${String(selectedDate.getMonth() + 1).padStart(2, "0")}`;
    const monthNames = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"];
    const annualOption = `<option value="${year}" ${year > now.getFullYear() ? "disabled" : ""}>Anual ${year}</option>`;
    elements.redtagMonth.innerHTML = annualOption + monthNames.map((name, index) => {
        const value = `${year}-${String(index + 1).padStart(2, "0")}`;
        const future = year > now.getFullYear() || (year === now.getFullYear() && index > now.getMonth());
        return `<option value="${value}" ${future ? "disabled" : ""}>${name} ${year}</option>`;
    }).join("");
    const requested = [...elements.redtagMonth.options].some(option => option.value === previousValue && !option.disabled)
        ? previousValue : defaultMonth;
    const option = [...elements.redtagMonth.options].find(item => item.value === requested && !item.disabled)
        || [...elements.redtagMonth.options].reverse().find(item => !item.disabled);
    if (option) elements.redtagMonth.value = option.value;
    renderRedtagDayOptions();
}

/** Genera el filtro de día disponible para el mes REDTAG elegido. */
function renderRedtagDayOptions() {
    const previousValue = elements.redtagDay.value;
    const selectedMonth = elements.redtagMonth.value;
    if (!/^\d{4}-\d{2}$/.test(selectedMonth)) {
        elements.redtagDay.innerHTML = '<option value="">Todos los días</option>';
        elements.redtagDay.disabled = true;
        return;
    }
    const [year, month] = selectedMonth.split("-").map(Number);
    const daysInMonth = new Date(year, month, 0).getDate();
    elements.redtagDay.innerHTML = '<option value="">Todos los días</option>'
        + Array.from({ length: daysInMonth }, (_, index) => {
            const day = String(index + 1).padStart(2, "0");
            return `<option value="${day}">${day}</option>`;
        }).join("");
    elements.redtagDay.disabled = false;
    elements.redtagDay.value = previousValue && Number(previousValue) <= daysInMonth ? previousValue : "";
}

function renderSapAuthor(order) {
    const author = String(order.author || "").trim();
    const name = String(order.author_name || "").trim();
    if (!name || name.toLocaleUpperCase("es") === author.toLocaleUpperCase("es")) {
        return `<span class="table-primary">${escapeHtml(author || "No identificado")}</span>`;
    }
    return `<span class="table-primary">${escapeHtml(name)}</span><span class="table-secondary">${escapeHtml(author)}</span>`;
}

function formatSapWork(order) {
    return order.work_reported === false || order.work_reported === 0
        ? "N/D"
        : formatNumber(Number(order.work || 0) * 60);
}

/** Renderiza la tabla de órdenes SAP filtradas y sus comparaciones OEE. */
function renderSap() {
    if (!state.data) return;
    const orders = [...filteredSap()].sort(compareSapOrders);
    document.querySelector("#sapPeriodDetail").textContent = "Diario · Noche 23–07 · Mañana 07–15 · Tarde 15–23";
    renderSapAssignmentNotice(orders);
    elements.sapRows.innerHTML = orders.map(order => `
        <tr>
            <td>${renderSapAuthor(order)}</td>
            <td><span class="shift-badge" style="--shift-color:${safeColor(shiftColors()[order.assigned_shift])}">${escapeHtml(order.assigned_shift || "Sin asignar")}</span></td>
            <td><span class="table-primary">${escapeHtml(order.equipment)}</span><span class="table-secondary">${escapeHtml(order.area)} · Horario ${escapeHtml(order.sap_shift)} · Turno técnico ${escapeHtml(order.redtag_shift || "Sin asignar")}</span></td>
            <td class="failure-cell"><span class="table-primary">${escapeHtml(order.description)}</span>${renderCircumstance(order.circumstance || order.detail)}</td>
            <td><span class="order-link">${escapeHtml(order.sap_order || "—")}</span></td>
            <td class="work-cell">${formatSapWork(order)}</td>
            <td class="downtime-cell">${order.downtime} min</td>
            <td>${renderOrderApsTime(order)}</td>
        </tr>`).join("");
    elements.sapEmpty.hidden = orders.length > 0;
    document.querySelectorAll("[data-sap-sort]").forEach(button => {
        const active = button.dataset.sapSort === state.sapSort.key;
        button.setAttribute("aria-sort", active ? (state.sapSort.direction === "asc" ? "ascending" : "descending") : "none");
        button.classList.toggle("active", active);
        const icon = active && state.sapSort.direction === "asc" ? "arrow-up" : "arrow-down";
        const iconElement = document.createElement("i");
        iconElement.dataset.lucide = icon;
        button.querySelector("[data-lucide]")?.replaceWith(iconElement);
    });
    window.lucide?.createIcons();
}

/** Advierte cuando el aviso SAP se registró contra un turno y no contra un técnico. */
function renderSapAssignmentNotice(orders) {
    if (!elements.sapAssignmentNotice) return;
    const unassigned = orders.filter(order => isSapOrderUnassigned(order.author));
    elements.sapAssignmentNotice.hidden = unassigned.length === 0;
    if (!unassigned.length) {
        elements.sapAssignmentNotice.innerHTML = "";
        return;
    }
    const orderNumbers = unassigned.map(order => order.sap_order || "sin número").join(", ");
    const label = unassigned.length === 1 ? "Aviso SAP sin técnico asignado" : "Avisos SAP sin técnico asignado";
    elements.sapAssignmentNotice.innerHTML = `<i data-lucide="user-x"></i><div><strong>${label}: ${unassigned.length}</strong><span>Orden${unassigned.length === 1 ? "" : "es"}: ${escapeHtml(orderNumbers)}. Asigne un técnico para dar seguimiento.</span></div>`;
}

/** Identifica únicamente autores usados como marcador de turno o ausencia de responsable. */
function isSapOrderUnassigned(author) {
    const value = String(author || "").trim().toLocaleUpperCase("es");
    return !value || /^(?:TURNO\s*[A-D]|SIN\s+ASIGNAR|SIN\s+AUTOR|N\/?A|-+)$/.test(value);
}

/** Compara las filas SAP según el encabezado seleccionado. */
function compareSapOrders(first, second) {
    const { key, direction } = state.sapSort;
    const numericKeys = new Set(["work", "downtime"]);
    const firstValue = numericKeys.has(key) ? Number(first[key] || 0) : String(first[key] || "");
    const secondValue = numericKeys.has(key) ? Number(second[key] || 0) : String(second[key] || "");
    const comparison = numericKeys.has(key)
        ? firstValue - secondValue
        : String(firstValue).localeCompare(String(secondValue), "es", { numeric: true, sensitivity: "base" });
    return direction === "asc" ? comparison : -comparison;
}

/** Muestra circunstancias SAP o el detalle disponible de la orden. */
function renderCircumstance(detail) {
    const text = String(detail || "").trim();
    if (!text) return `<span class="table-secondary">Sin detalle SAP</span>`;
    return `<details class="failure-detail"><summary>${escapeHtml(truncate(text, 90))}<span>Ver detalle completo</span></summary><p>${escapeHtml(text)}</p></details>`;
}

/** Muestra el tiempo APS diario cobrado para la máquina y franja de la orden SAP. */
function renderOrderApsTime(order) {
    const period = state.data.oee_breakdown.daily_by_shift[order.sap_shift];
    const machine = machineCode(order.equipment);
    const rows = (period?.top_reasons || []).filter(reason => machineCode(reason.machine) === machine);
    if (!rows.length) {
        return `<span class="comparison-state missing">Sin tiempo APS</span>`;
    }
    const minutes = rows.reduce((total, reason) => total + Number(reason.minutes || 0), 0);
    return `<span class="comparison-state match">${formatNumber(minutes)} min</span>`;
}

/** Extrae el identificador HF### usado para agrupar registros de máquinas. */
function machineCode(value) {
    return String(value || "").match(/HF\d{3}/i)?.[0]?.toUpperCase() || String(value || "");
}

/** Renderiza la tabla diaria de cierres REDTAG y su jerarquía GDM. */
function renderRedtags() {
    if (!state.data) return;
    const redtags = filteredRedtags();
    const colors = shiftColors();
    elements.redtagRows.innerHTML = redtags.map(redtag => `
        <tr>
            <td class="table-primary">${escapeHtml(redtag.tag_number)}</td>
            <td><span class="shift-badge" style="--shift-color:${safeColor(colors[redtag.shift])}">${escapeHtml(redtag.shift)}</span></td>
            <td><span class="table-primary">${escapeHtml(redtag.machine)}</span><span class="table-secondary">${escapeHtml(redtag.subsystem_code || "Sin código")} · ${escapeHtml(redtag.subsystem_path || "Sin asociación")}</span></td>
            <td><span class="table-primary">${escapeHtml(redtag.sap_notification || "Sin aviso")}</span><span class="table-secondary">${redtag.sap_order_excluded ? "Orden fuera de TBM" : `Orden ${escapeHtml(redtag.sap_order || "sin asignar")}`}</span></td><td class="table-primary">${escapeHtml(redtag.technician)}</td>
            <td>${formatDateTime(redtag.closed_at)}</td><td>${escapeHtml(redtag.description || "—")}</td>
        </tr>`).join("");
    elements.redtagEmpty.hidden = redtags.length > 0;
}

/** Muestra cierres históricos que no pertenecen a los turnos operativos configurados. */
function renderOtherRedtags() {
    const redtags = state.data.other_redtags || [];
    elements.otherRedtagRows.innerHTML = redtags.map(redtag => `
        <tr>
            <td class="table-primary">${escapeHtml(redtag.tag_number)}</td>
            <td><span class="table-primary">${escapeHtml(redtag.machine)}</span><span class="table-secondary">${escapeHtml(redtag.subsystem_code || "Sin código")} · ${escapeHtml(redtag.subsystem_path || "Sin asociación")}</span></td>
            <td><span class="table-primary">${escapeHtml(redtag.sap_notification || "Sin aviso")}</span><span class="table-secondary">${redtag.sap_order_excluded ? "Orden fuera de TBM" : `Orden ${escapeHtml(redtag.sap_order || "sin asignar")}`}</span></td>
            <td class="table-primary">${escapeHtml(redtag.user_close || "Sin Userclose")}</td>
            <td>${formatDateTime(redtag.closed_at)}</td>
            <td>${escapeHtml(redtag.description || "—")}</td>
        </tr>`).join("");
    elements.otherRedtagEmpty.hidden = redtags.length > 0;
}

/** Muestra las asignaciones REDTAG guardadas para el día seleccionado del tablero. */
function renderRedtagAssignments() {
    const assignments = state.data.redtag_assignment_cards || [];
    elements.redtagAssignmentsDetail.textContent = `Asignaciones abiertas al ${state.data.date}`;
    elements.redtagAssignmentRows.innerHTML = assignments.map(card => `
        <tr>
            <td class="table-primary">${escapeHtml(card.tag_number)}</td>
            <td class="table-primary">${escapeHtml(card.machine)}</td>
            <td class="table-primary">${escapeHtml(card.notification || "Sin aviso")}</td>
            <td class="table-primary">${escapeHtml(card.assigned_to)}</td>
            <td class="table-primary">${escapeHtml(card.technician || card.assigned_to)}</td>
            <td>${formatDateTime(card.created_at)}</td>
            <td>${escapeHtml(card.description || "—")}</td>
        </tr>`).join("");
    elements.redtagAssignmentEmpty.hidden = assignments.length > 0;
}

/** Dibuja el desempeño técnico, aplicando el día REDTAG seleccionado a los cierres. */
function renderTechnicians() {
    const closedByTechnician = filteredRedtags().reduce((counts, redtag) => {
        counts[redtag.technician] = (counts[redtag.technician] || 0) + 1;
        return counts;
    }, {});
    const entries = (state.data.metrics.redtag_technician_performance || []).map(item => ({
        ...item,
        closed: closedByTechnician[item.technician] || 0,
    }))
        .filter(item => state.activeRedtagShift === "all" || item.shift === state.activeRedtagShift)
        .sort((first, second) => second.assigned - first.assigned || second.closed - first.closed);
    const maximum = Math.max(...entries.map(item => item.assigned), 1);
    elements.technicianBars.innerHTML = entries.length ? entries.map(item => {
        const assignedLabel = `${item.assigned} asignada${item.assigned === 1 ? "" : "s"}`;
        const closedLabel = `${item.closed} cerrada${item.closed === 1 ? "" : "s"}`;
        return `<div class="bar-item"><header><strong>${escapeHtml(item.technician)}</strong><span>${assignedLabel} · ${closedLabel}</span></header>
        <div class="bar-track" title="${assignedLabel} · ${closedLabel}"><div class="bar-fill" style="width:${(item.closed / maximum) * 100}%"></div></div></div>`;
    }).join("") : `<div class="empty-state"><p>No hay técnicos habilitados para este turno.</p></div>`;
}

/** Resume los cierres mensuales para cada turno REDTAG. */
function renderShiftSummary() {
    const counts = state.data.metrics.redtags_by_shift;
    elements.shiftSummary.innerHTML = state.data.shifts.map(shift => `
        <div class="shift-summary-row" style="--shift-color:${safeColor(shift.color)}"><span class="summary-swatch"></span><span>${escapeHtml(shiftLabel(shift.name))}</span><strong>${counts[shift.name] || 0}</strong></div>`).join("");
}

/** Crea los controles de color de cada turno técnico editable. */
function renderShiftEditor() {
    document.querySelector("#shiftEditorList").innerHTML = state.data.shifts.map(shift => `
        <div class="shift-editor" data-name="${escapeHtml(shift.name)}" style="--shift-color:${safeColor(shift.color)}">
            <strong title="${escapeHtml(shiftLabel(shift.name))}">${escapeHtml(shift.name)}</strong>
            <label>Color<input type="color" name="color" value="${safeColor(shift.color)}"></label>
        </div>`).join("");
    document.querySelector("#breakdownTargetPercent").value = Number(state.data.breakdown_target_percent || 3.18).toFixed(2);
}

/** Guarda en paralelo todos los turnos mostrados en el editor. */
async function saveShifts(event) {
    event.preventDefault();
    const editors = [...document.querySelectorAll(".shift-editor")];
    const targetPercent = Number(document.querySelector("#breakdownTargetPercent").value);
    try {
        await Promise.all([...editors.map(editor => {
            const shift = state.data.shifts.find(item => item.name === editor.dataset.name);
            return postJson("/api/shifts", {
                name: editor.dataset.name,
                start_time: shift.start_time,
                end_time: shift.end_time,
                color: editor.querySelector("[name='color']").value,
                enabled: true,
            });
        }), postJson("/api/breakdown-target", { target_percent: targetPercent })]);
        document.querySelector("#shiftsDialog").close();
        showToast("Turnos y objetivo Breakdown actualizados.");
        await loadDashboard();
    } catch (error) { showToast(error.message, true); }
}

/** Ejecuta una solicitud JSON POST y normaliza los errores de la API. */
async function postJson(url, payload) {
    const response = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "No se pudo guardar el registro.");
    return result;
}

// Utilidades de presentación, formato regional y protección del HTML generado.
function localIsoDate() {
    const today = new Date();
    const localDate = new Date(today.getTime() - today.getTimezoneOffset() * 60_000);
    return localDate.toISOString().slice(0, 10);
}
function shiftColors() { return Object.fromEntries(state.data.shifts.map(shift => [shift.name, shift.color])); }
function shiftLabel(name) { return name === "PM" ? "PM · Mantenimiento preventivo" : `Turno ${name}`; }
function safeColor(value) { return /^#[0-9a-f]{6}$/i.test(value || "") ? value : "#65717d"; }
function formatNumber(value) { return Number(value || 0).toLocaleString("es-CL", { maximumFractionDigits: 1 }); }
function formatMinutes(value) { return Number(value || 0).toLocaleString("es-CL", { maximumFractionDigits: 0 }); }

function formatUsd(value) { return Number(value || 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
function formatPercent(value) { return Number(value || 0).toLocaleString("es-CL", { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
function truncate(value, length) { return value.length > length ? `${value.slice(0, length)}…` : value; }
function formatDateTime(value) { return new Intl.DateTimeFormat("es-CL", { dateStyle: "short", timeStyle: "short" }).format(new Date(value)); }
function escapeHtml(value) { const node = document.createElement("span"); node.textContent = String(value ?? ""); return node.innerHTML; }
/** Muestra una notificación temporal de éxito o error. */
function showToast(message, isError = false) {
    elements.toast.textContent = message;
    elements.toast.className = `toast show ${isError ? "error" : ""}`;
    window.setTimeout(() => { elements.toast.className = "toast"; }, 3200);
}

/** Muestra las asociaciones actuales entre técnicos y turnos. */
function renderTechnicianEditor() {
    const shiftSelect = document.querySelector("#technicianForm [name='shift_name']");
    shiftSelect.innerHTML = state.data.shifts.map(shift =>
        `<option value="${escapeHtml(shift.name)}">${escapeHtml(shiftLabel(shift.name))}</option>`
    ).join("");
    const list = document.querySelector("#technicianList");
    list.innerHTML = state.data.technicians.length ? state.data.technicians.map(technician => `
        <div class="technician-row"><strong>${escapeHtml(technician.employee_id)}</strong><span>${escapeHtml(technician.name)}</span><span>${escapeHtml(shiftLabel(technician.shift_name))}</span><button type="button" class="icon-button remove-technician" data-employee-id="${escapeHtml(technician.employee_id)}" aria-label="Eliminar ${escapeHtml(technician.name)}" title="Eliminar técnico"><i data-lucide="trash-2"></i></button></div>`
    ).join("") : `<p class="dialog-copy">Todavía no hay técnicos asociados.</p>`;
    list.querySelectorAll(".remove-technician").forEach(button => button.addEventListener("click", () => removeTechnician(button.dataset.employeeId)));
    window.lucide?.createIcons();
}

/** Crea o actualiza una asociación de técnico y vuelve a cargar el dashboard. */
async function saveTechnician(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const payload = Object.fromEntries(new FormData(form));
    try {
        await postJson("/api/technicians", {...payload, enabled: true});
        form.reset();
        showToast("Técnico asociado al turno.");
        await loadDashboard();
        renderTechnicianEditor();
    } catch (error) { showToast(error.message, true); }
}

/** Elimina una asociación sin alterar tarjetas REDTAG ni cierres históricos. */
async function removeTechnician(employeeId) {
    try {
        const response = await fetch(`/api/technicians/${encodeURIComponent(employeeId)}`, { method: "DELETE" });
        if (!response.ok) {
            const result = await response.json();
            throw new Error(result.error || "No se pudo eliminar el técnico.");
        }
        showToast("Técnico eliminado del grupo.");
        await loadDashboard();
        renderTechnicianEditor();
    } catch (error) { showToast(error.message, true); }
}

/** Selecciona el ranking general o el correspondiente al turno REDTAG activo. */
function filteredTechnicianClosures() {
    return state.activeRedtagShift === "all"
        ? state.data.metrics.closures_by_technician
        : state.data.metrics.closures_by_technician_by_shift[state.activeRedtagShift] || {};
}

/** Dibuja la evolución mensual APS disponible y su meta para el año seleccionado. */
function renderAnnualBreakdown() {
    const history = state.data.oee_breakdown_history || [];
    const entries = history.filter(item => item.minutes > 0 || item.percent > 0);
    const targetPercent = 3.18;
    const totalElement = document.querySelector("#annualBreakdownTotal");
    if (!entries.length) {
        totalElement.textContent = "Sin datos";
        elements.annualBreakdownChart.innerHTML = `<div class="chart-empty">No hay acumulados APS mensuales guardados para este año.</div>`;
        return;
    }
    const maximum = Math.max(...history.map(item => item.percent), targetPercent, 1);
    const maximumOrders = Object.fromEntries((state.data.sap_monthly_max_downtime || []).map(item => [item.month, item.order]));
    totalElement.textContent = `${entries.length} mes${entries.length === 1 ? "" : "es"} con datos`;
    const width = 960;
    const height = 300;
    const padding = { left: 56, right: 25, top: 28, bottom: 48 };
    const chartWidth = width - padding.left - padding.right;
    const chartHeight = height - padding.top - padding.bottom;
    const x = index => padding.left + (index * chartWidth / 11);
    const y = value => padding.top + chartHeight - (value / maximum * chartHeight);
    const grid = [0, .25, .5, .75, 1].map(ratio => {
        const value = maximum * ratio;
        const position = y(value);
        return `<line x1="${padding.left}" y1="${position}" x2="${width - padding.right}" y2="${position}" class="xy-grid"/><text x="${padding.left - 9}" y="${position + 4}" class="xy-y-label">${formatPercent(value)}%</text>`;
    }).join("");
    const months = history.map((item, index) => ({ ...item, index, order: maximumOrders[item.selected_month] }));
    const actualPoints = months.filter(item => item.minutes > 0 || item.percent > 0);
    const actualPath = actualPoints.map((item, index) => `${index ? "L" : "M"}${x(item.index)},${y(item.percent)}`).join(" ");
    const targetPath = months.map((item, index) => `${index ? "L" : "M"}${x(index)},${y(targetPercent)}`).join(" ");
    const xLabels = months.map(item => `<text x="${x(item.index)}" y="${height - 20}" class="xy-x-label">${escapeHtml(monthLabel(item.selected_month))}</text>`).join("");
    const points = actualPoints.map(item => {
        const detail = item.order ? `Mayor parada: orden ${item.order.sap_order} · ${formatNumber(item.order.downtime)} min` : "Sin tiempo de parada SAP para identificar la orden mayor.";
        const clickable = item.order ? "clickable" : "";
        return `<g class="xy-point ${clickable}" data-month="${escapeHtml(item.selected_month)}" data-tooltip="${escapeHtml(`${monthLabel(item.selected_month)} · ${formatPercent(item.percent)}% · ${detail}`)}"><circle cx="${x(item.index)}" cy="${y(item.percent)}" r="6"/><text x="${x(item.index)}" y="${y(item.percent) - 11}" class="xy-value">${formatPercent(item.percent)}%</text></g>`;
    }).join("");
    elements.annualBreakdownChart.innerHTML = `<div class="xy-legend"><span class="xy-actual-key">Breakdown APS</span><span class="xy-target-key">Meta APS fija 3,18%</span><small>Pase el cursor por un punto para ver la mayor parada; haga clic para abrir la orden.</small></div><div class="xy-tooltip" role="status" aria-live="polite"></div><svg viewBox="0 0 ${width} ${height}" role="img" aria-label="Breakdown APS por mes"><text x="${padding.left}" y="14" class="xy-axis-title">Breakdown %</text>${grid}<path d="${targetPath}" class="xy-target-line"/><path d="${actualPath}" class="xy-actual-line"/>${points}${xLabels}<text x="${width / 2}" y="${height - 2}" class="xy-axis-title xy-axis-x">Mes</text></svg>`;
    const tooltip = elements.annualBreakdownChart.querySelector(".xy-tooltip");
    elements.annualBreakdownChart.querySelectorAll(".xy-point").forEach(point => {
        point.addEventListener("mouseenter", () => { tooltip.textContent = point.dataset.tooltip; tooltip.classList.add("visible"); });
        point.addEventListener("mouseleave", () => tooltip.classList.remove("visible"));
        if (point.classList.contains("clickable")) point.addEventListener("click", () => openSapOrderFromChart(point.dataset.month));
    });
}

/** Abre la orden de mayor parada en un modal y bloquea el dashboard hasta cerrarlo. */
function openSapOrderFromChart(month) {
    const order = (state.data.sap_monthly_max_downtime || []).find(item => item.month === month)?.order;
    if (!order) return;
    document.querySelector("#breakdownOrderTitle").textContent = `Orden ${order.sap_order}`;
    elements.breakdownOrderContent.innerHTML = `
        <div class="breakdown-order-metric"><span>Mayor parada SAP</span><strong>${formatNumber(order.downtime)} min</strong></div>
        <dl class="breakdown-order-details">
            <div><dt>Mes APS</dt><dd>${escapeHtml(monthLabel(month))}</dd></div>
            <div><dt>Fecha de aviso</dt><dd>${escapeHtml(order.occurred_at)}</dd></div>
            <div><dt>Autor</dt><dd>${escapeHtml(order.detail || "Sin autor")}</dd></div>
            <div><dt>Descripción de la orden</dt><dd>${escapeHtml(order.description || "Sin descripción")}</dd></div>
        </dl>`;
    elements.breakdownOrderDialog.showModal();
}

function monthLabel(value) { return new Date(`${value}-01T12:00:00`).toLocaleDateString("es-CL", { month: "short" }); }

/** Solicita una actualización en segundo plano que alimenta SQLite. */
async function syncCachedSources() {
    try {
        const response = await fetch("/api/sync", { method: "POST" });
        const result = await response.json();
        if (!response.ok && response.status !== 409) throw new Error(result.error || "No se pudo iniciar la sincronización.");
        setSyncing(true);
        monitorSyncStatus();
        showToast("Sincronización iniciada. El dashboard usará SQLite al terminar.");
    } catch (error) {
        showToast(error.message, true);
    }
}

/** Mantiene los controles de lectura bloqueados mientras SQLite se actualiza. */
function setSyncing(running) {
    elements.generateShiftReport.disabled = running;
}

/** Habilita Refrescar una vez que el proceso de sincronización termina. */
async function monitorSyncStatus() {
    try {
        const response = await fetch("/api/sync/status");
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || "No se pudo consultar la sincronización.");
        if (result.running) {
            window.setTimeout(monitorSyncStatus, 3000);
            return;
        }
        setSyncing(false);
        showToast("Sincronización terminada. Ya puede refrescar el dashboard.");
    } catch (error) {
        setSyncing(false);
        showToast(error.message, true);
    }
}

/** Muestra el BD% APS asociado al turno predominante de cada franja SAP. */
function renderShiftPerformance() {
    const target = Number(state.data.breakdown_target_percent || 3.18);
    const dailyBreakdown = Number(state.data.oee_breakdown?.daily_by_shift?.all?.percent || 0);
    const breakdownByPeriod = state.data.sap_shift_breakdown;
    const sapShiftOrder = { "Mañana": 0, "Tarde": 1, "Noche": 2 };
    const shifts = state.data.shifts
        .filter(shift => shift.enabled)
        .map(shift => ({ ...shift, period: breakdownByPeriod?.[shift.name] }))
        .filter(shift => shift.period?.status === "ok")
        .sort((left, right) => (sapShiftOrder[left.period.source_shift] ?? 3) - (sapShiftOrder[right.period.source_shift] ?? 3));
    const values = shifts.map(shift => Number(shift.period?.percent || 0));
    const maximum = Math.max(1, Math.ceil(Math.max(target, ...values) * 2) / 2);
    const width = 440;
    const height = 190;
    const padding = { left: 38, right: 22, top: 24, bottom: 40 };
    const plotWidth = width - padding.left - padding.right;
    const plotHeight = height - padding.top - padding.bottom;
    const x = index => padding.left + plotWidth * (index + .5) / shifts.length;
    const y = value => height - padding.bottom - Number(value || 0) / maximum * plotHeight;
    const ticks = Array.from({ length: 5 }, (_, index) => maximum * index / 4);
    const grid = ticks.map(value => `<line class="shift-performance-grid" x1="${padding.left}" y1="${y(value)}" x2="${width - padding.right}" y2="${y(value)}"/><text class="shift-performance-tick shift-performance-y-tick" x="${padding.left - 7}" y="${y(value) + 4}">${formatPercent(value)}%</text>`).join("");
    const rows = shifts.map((shift, index) => {
        const period = shift.period;
        const shiftLabel = period?.source_shift ? `Turno ${shift.name} · ${period.source_shift}` : `Turno ${shift.name}`;
        const label = `<text class="shift-performance-label shift-performance-x-label" x="${x(index)}" y="${height - 8}">${escapeHtml(shiftLabel)}</text>`;
        const detail = `APS ${period.source_shift} · ${formatNumber(period.minutes)} min · ${formatNumber(period.frequency)} eventos · ${period.order_count}/${period.total_orders} órdenes`;
        const valueLabel = `${formatPercent(period.percent)}%`;
        const valueY = Math.max(padding.top + 13, y(period.percent) - 10);
        const valueWidth = Math.max(38, valueLabel.length * 7 + 10);
        return `<g><title>${escapeHtml(`Turno ${shift.name}: ${valueLabel} BD. ${detail}`)}</title>${label}<line class="shift-performance-bar" x1="${x(index)}" y1="${height - padding.bottom}" x2="${x(index)}" y2="${y(period.percent)}" style="stroke:${safeColor(shift.color)}"/><circle class="shift-performance-point" cx="${x(index)}" cy="${y(period.percent)}" r="5" style="fill:${safeColor(shift.color)}"/><rect class="shift-performance-value-backdrop" x="${x(index) - valueWidth / 2}" y="${valueY - 12}" width="${valueWidth}" height="16" rx="2"/><text class="shift-performance-value" x="${x(index)}" y="${valueY}">${valueLabel}</text></g>`;
    }).join("");
    elements.shiftPerformance.innerHTML = `<svg class="shift-performance-xy" viewBox="0 0 ${width} ${height}" role="img" aria-label="Turnos en eje horizontal y porcentaje Breakdown APS en eje vertical"><text class="shift-performance-axis" x="${padding.left}" y="11">Breakdown del día: ${formatPercent(dailyBreakdown)}%</text><text class="shift-performance-target-label" x="${width - padding.right}" y="11">Objetivo: ${formatPercent(target)}%</text>${grid}<line class="shift-performance-target" x1="${padding.left}" y1="${y(target)}" x2="${width - padding.right}" y2="${y(target)}"/>${rows}</svg>`;
}

/** Genera el reporte desde el snapshot ya cargado en el dashboard. */
async function generateShiftReport() {
    if (state.activeSapShift === "all") {
        showToast("Seleccione Noche, Mañana o Tarde en el filtro de turnos SAP.", true);
        return;
    }
    showShiftReportLoading();
    try {
        const reportData = state.data;
        if (!reportData) throw new Error("No hay datos cargados para generar el reporte.");
        renderShiftReport(reportData);
    } catch (error) {
        showToast(error.message || "No se pudo generar el reporte.", true);
        elements.shiftReportContent.innerHTML = '<p class="report-empty">No fue posible generar el reporte desde los datos cargados.</p>';
        setShiftReportLoading(false, false);
        return;
    }
    setShiftReportLoading(false);
}

/** Abre el reporte mientras se prepara su vista desde el snapshot local. */
function showShiftReportLoading() {
    state.shiftReportLoading = true;
    elements.shiftReportContent.className = "shift-report-content";
    elements.shiftReportContent.innerHTML = '<p class="report-empty"><i data-lucide="loader-circle"></i> Actualizando datos operativos...</p>';
    setShiftReportLoading(true);
    if (!elements.shiftReportDialog.open) elements.shiftReportDialog.showModal();
    window.lucide?.createIcons();
}

/** Controla acciones del reporte mientras se espera la actualización confirmada. */
function setShiftReportLoading(loading, copyEnabled = true) {
    state.shiftReportLoading = loading;
    elements.copyShiftReport.disabled = loading || !copyEnabled;
    elements.shiftReportDialog.querySelectorAll(".close-dialog").forEach(button => { button.disabled = loading; });
}

/** Indica si el filtro seleccionado coincide con el turno SAP en curso de hoy. */
function isActiveSapShiftToday() {
    if (elements.date.value !== localIsoDate()) return false;
    const currentHour = new Date().getHours();
    const currentShift = currentHour >= 7 && currentHour < 15
        ? "Mañana"
        : currentHour >= 15 && currentHour < 23 ? "Tarde" : "Noche";
    return state.activeSapShift === currentShift;
}

/** Captura un reporte como PNG para copiarlo o descargarlo. */
async function captureReportImage(element, options = {}) {
    if (!window.html2canvas) throw new Error("No se pudo cargar el generador de imágenes.");
    const canvas = await window.html2canvas(element, {
        backgroundColor: "#ffffff",
        scale: 3,
        useCORS: true,
        ...options,
    });
    const image = await new Promise(resolve => canvas.toBlob(resolve, "image/png"));
    if (!image) throw new Error("No se pudo crear la imagen del reporte.");
    return image;
}

/** Descarga el PNG cuando el navegador no puede escribir imágenes en el portapapeles. */
function downloadCapturedImage(image, filename = `reporte-correctivo-${elements.date.value}-${state.activeSapShift.toLowerCase()}.png`) {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(image);
    link.download = filename;
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(link.href), 0);
}

/** Copia una imagen si el contexto del navegador lo permite. */
async function copyCapturedImage(image) {
    if (!window.isSecureContext || !navigator.clipboard?.write || !window.ClipboardItem) return false;
    await navigator.clipboard.write([new ClipboardItem({ "image/png": image })]);
    return true;
}

/** Copia el recuadro operativo del reporte como PNG en el portapapeles. */
async function copyShiftReportImage() {
    const originalContent = elements.copyShiftReport.innerHTML;
    elements.copyShiftReport.disabled = true;
    elements.copyShiftReport.innerHTML = '<i data-lucide="loader-circle"></i> Copiando...';
    window.lucide?.createIcons();
    try {
        const image = await captureReportImage(elements.shiftReportCapture);
        try {
            if (await copyCapturedImage(image)) {
                showToast("Imagen del reporte copiada al portapapeles.");
            } else {
                downloadCapturedImage(image);
                showToast("El navegador no permite copiar imágenes desde HTTP; se descargó el PNG.");
            }
        } catch (error) {
            downloadCapturedImage(image);
            showToast("El portapapeles fue bloqueado; se descargó el PNG del reporte.");
        }
    } catch (error) {
        showToast(`No se pudo generar la imagen: ${error.message}`, true);
    } finally {
        elements.copyShiftReport.disabled = false;
        elements.copyShiftReport.innerHTML = originalContent;
        window.lucide?.createIcons();
    }
}

/** Construye el resumen inmutable que se captura o comparte con el equipo del turno. */
function renderShiftReport(reportData) {
    const sapShift = state.activeSapShift;
    const reportPeriod = reportData.oee_breakdown?.daily_by_shift?.[sapShift] || {};
    const dashboardPeriod = state.data?.oee_breakdown?.daily_by_shift?.[sapShift] || {};
    const period = reportPeriod.top_reasons?.length ? reportPeriod : { ...dashboardPeriod, ...reportPeriod, top_reasons: dashboardPeriod.top_reasons || [] };
    const target = Number(reportData.breakdown_target_percent || 3.18);
    const actual = Number(period.percent || 0);
    const operationalShift = Object.entries(reportData.sap_shift_breakdown || {})
        .find(([, value]) => value?.source_shift === sapShift)?.[0] || "Sin asignar";
    const closedRedtags = reportData.redtags.filter(redtag =>
        redtag.closed_at?.startsWith(reportData.date) && redtag.shift === operationalShift
    ).length;
    const status = actual <= target ? "EN OBJETIVO" : "SOBRE OBJETIVO";
    const statusClass = actual <= target ? "on-target" : "over-target";
    const production = Number(period.total_product_count || 0);
    const offenders = (period.top_reasons || []).slice(0, 3);
    const tiresPerMinute = Number(reportData.production_loss_estimate?.tires_per_minute || 0);
    const nativeLossUnits = Number(reportData.nativeProductionLoss?.units);
    const hasNativeLoss = reportData.nativeProductionLoss?.status === "ok" && Number.isFinite(nativeLossUnits);
    const estimatedTires = Math.round(hasNativeLoss ? nativeLossUnits : Number(period.minutes || 0) * tiresPerMinute);
    const tireUnitCostUsd = Number(reportData.production_loss_estimate?.tire_unit_cost_usd || 0);
    const estimatedCostUsd = estimatedTires * tireUnitCostUsd;
    // El reporte conserva el detalle SAP completo visible en el dashboard; la recarga sólo actualiza los KPIs externos.
    const sapOrders = (state.data?.sap_orders?.length ? state.data.sap_orders : reportData.sap_orders)
        .filter(order => order.sap_shift === sapShift)
        .sort((left, right) => Number(right.downtime || 0) - Number(left.downtime || 0));
    const isNotifiedOrder = order => /orden\s+notificada/i.test(String(order.status || ""));
    const notifiedOrders = sapOrders.filter(isNotifiedOrder).length;
    const notifiedShare = sapOrders.length ? notifiedOrders / sapOrders.length * 100 : 0;
    const reportDensity = sapOrders.length > 16 ? "report-ultra-compact" : sapOrders.length > 8 ? "report-dense" : sapOrders.length > 4 ? "report-compact" : "";
    const maximum = Math.max(...offenders.map(row => Number(row.minutes || 0)), 1);
    document.querySelector("#shiftReportEyebrow").textContent = `REPORTE TURNO CORRECTIVO TBM · TURNO ${sapShift.toUpperCase()}`;
    const reportShiftBadge = document.querySelector("#shiftReportShift");
    reportShiftBadge.textContent = `Turno ${operationalShift === "Sin asignar" ? "?" : operationalShift}`;
    reportShiftBadge.style.setProperty("--shift-color", safeColor(shiftColors()[operationalShift]));
    document.querySelector("#shiftReportTimestamp").textContent = `${formatReportDate(reportData.date)} · Reporte generado ${new Date().toLocaleTimeString("es-CL", { hour: "2-digit", minute: "2-digit" })}`;
    elements.shiftReportContent.className = `shift-report-content ${reportDensity}`;
    elements.shiftReportContent.innerHTML = `
        <section class="report-verdict ${statusClass}">
            <span>Estado del Breakdown</span><strong>${status}</strong>
            <p>${formatPercent(actual)}% frente a objetivo ${formatPercent(target)}%</p>
        </section>
        <section class="report-kpis" aria-label="Indicadores del turno">
            <article><span>Breakdown APS</span><strong>${formatPercent(actual)}%</strong><small>${formatMinutes(period.minutes || 0)} min perdidos · ${formatNumber(period.frequency || 0)} eventos</small></article>
            <article><span>Producción APS</span><strong>${production ? formatNumber(production) : "N/D"}</strong><small>${production ? "neumáticos producidos en el turno" : "APS no informó Product Count para este turno"}</small></article>
            <article><span>REDTAG cerradas</span><strong>${reportData.sources?.redtag?.status === "unavailable" ? "N/D" : formatNumber(closedRedtags)}</strong><small>${operationalShift === "Sin asignar" ? "sin turno operativo asociado" : `equipo ${operationalShift} · cierre del día`}</small></article>
        </section>
        <section class="report-offenders">
            <div><p class="section-index">APS · TOP 3</p><h3>Top 3 Ofensores</h3></div>
            <ol>${offenders.length ? offenders.map((row, index) => `<li><span>${index + 1}</span><div><strong>${escapeHtml(row.machine)}</strong><small>${escapeHtml(row.reason)} · ${formatNumber(row.frequency || 0)} eventos</small><i><b style="width:${Number(row.minutes || 0) / maximum * 100}%"></b></i></div><em>${formatMinutes(row.minutes || 0)} min</em></li>`).join("") : "<li class=\"report-empty\">APS no devolvió ofensores para este turno.</li>"}</ol>
            <div class="report-offenders-total"><span>Total APS</span><div class="report-offenders-total-minutes"><strong>${formatNumber(period.minutes || 0)}</strong><small>minutos perdidos</small></div><small>${hasNativeLoss ? `${estimatedTires.toLocaleString("es-CL")} neumáticos perdidos APS` : tiresPerMinute > 0 ? `≈ ${estimatedTires.toLocaleString("es-CL")} neumáticos perdidos estimados` : "Estimación de neumáticos no disponible"}</small></div>
        </section>
        <section class="report-sap-orders">
            <div><p class="section-index">SAP · TURNO</p><h3>Órdenes SAP resumidas</h3></div>
            ${sapOrders.length ? `<div class="report-order-summary"><strong>${formatNumber(sapOrders.length)}<small>Órdenes</small></strong><span>vs.</span><strong class="notified">${formatNumber(notifiedOrders)}<small>Notificadas</small></strong><div class="report-order-bar" role="img" aria-label="Órdenes notificadas dentro del total de órdenes del turno"><b class="total"></b><b class="notified" style="width:${notifiedShare}%"></b></div></div><div class="report-sap-table-wrap"><table><colgroup><col class="report-sap-order-col"><col class="report-sap-machine-col"><col><col class="report-sap-shift-col"><col class="report-sap-status-col"><col class="report-sap-work-col"><col class="report-sap-downtime-col"></colgroup><thead><tr><th>Orden SAP</th><th>Máquina</th><th>Falla</th><th>Turno</th><th>Estado</th><th>Work min</th><th>Parada SAP</th></tr></thead><tbody>${sapOrders.map(order => { const notified = isNotifiedOrder(order); const assignedShift = /^[A-D]$/.test(order.assigned_shift || "") ? order.assigned_shift : "-"; const equipment = order.equipment || "-"; const machine = reportMachineCode(equipment); const description = order.description || "Sin título de falla"; return `<tr><td><strong>${escapeHtml(order.sap_order || "Sin número")}</strong></td><td class="report-order-machine" title="${escapeHtml(equipment)}">${escapeHtml(machine)}</td><td class="report-order-description" title="${escapeHtml(description)}">${escapeHtml(description)}</td><td><span class="report-order-shift">${escapeHtml(assignedShift)}</span></td><td><span class="report-order-status ${notified ? "notified" : "pending"}">${notified ? "Notificada" : "Sin notificar"}</span></td><td>${formatSapWork(order)}</td><td><strong>${formatNumber(order.downtime || 0)} min</strong></td></tr>`; }).join("")}</tbody></table></div>` : "<p class=\"report-empty\">No hay órdenes SAP registradas para este turno.</p>"}
        </section>
        <p class="report-export-date">Última exportación de datos: ${escapeHtml(formatSapExportDate(reportData.sap_export))}</p>`;
    fitShiftReportToViewport();
}

function formatSapExportDate(exportStatus) {
    if (exportStatus?.status === "failed") return "N/D (último intento fallido o incompleto)";
    if (exportStatus?.status !== "ok" || !exportStatus.synced_at) return "N/D";
    const timestamp = new Date(exportStatus.started_at || exportStatus.synced_at);
    if (Number.isNaN(timestamp.getTime())) return "N/D";
    const formatted = new Intl.DateTimeFormat("en-GB", {
        timeZone: "America/Santiago", day: "2-digit", month: "2-digit", year: "2-digit",
        hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    }).format(timestamp);
    return `${formatted} ${exportStatus.started_at ? "(inicio)" : "(fin; inicio no registrado)"}`;
}

/** Escala el bloque capturable hasta que todas las órdenes caben sin desplazamiento. */
function fitShiftReportToViewport() {
    const capture = document.querySelector("#shiftReportCapture");
    const dialog = elements.shiftReportDialog;
    capture.style.zoom = 1;
    const actionsHeight = dialog.querySelector(".dialog-actions").offsetHeight;
    const availableHeight = Math.max(160, window.innerHeight - actionsHeight - 48);
    const scale = Math.min(1, availableHeight / capture.scrollHeight);
    capture.style.zoom = scale;
}

/** Muestra un identificador HF uniforme en el reporte, sin el texto de ubicación SAP. */
function reportMachineCode(equipment) {
    const match = String(equipment || "").match(/HF-?(\d{3})/i);
    return match ? `HF-${match[1]}` : String(equipment || "-");
}

/** Convierte la fecha ISO en una etiqueta estable para la captura del reporte. */
function formatReportDate(value) {
    return new Intl.DateTimeFormat("es-CL", { weekday: "long", year: "numeric", month: "long", day: "numeric" }).format(new Date(`${value}T12:00:00`));
}

/** Carga un calendario 6x2 Excel después de validarlo en el servidor. */
async function uploadOperationalSchedule(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const response = await fetch("/api/operational-schedule/import", { method: "POST", body: new FormData(form) });
    const result = await response.json();
    if (!response.ok) {
        showToast(result.error || "No se pudo cargar el calendario.", true);
        return;
    }
    form.reset();
    showToast(`Calendario ${result.year} cargado: ${result.days} días.`);
    await loadDashboard();
}

/** Espera el proceso local de exportación sin bloquear la interfaz. */
async function waitForSync() {
    for (;;) {
        const response = await fetch("/api/sync/status", { cache: "no-store" });
        const status = await response.json();
        if (!response.ok) throw new Error(status.error || "No se pudo consultar la sincronización.");
        if (!status.running) return status;
        await new Promise(resolve => window.setTimeout(resolve, 1000));
    }
}

/** Renderiza la matriz APS de parámetros Hiperdrive por motor y máquina. */
function renderHyperdrive() {
    const hyperdrive = state.data.hyperdrive || { rows: [], detail: "Fuente no disponible." };
    const rows = hyperdrive.rows || [];
    const machines = [...new Set(rows.map(row => row.machine))].sort((left, right) => left.localeCompare(right, undefined, { numeric: true }));
    const sideOrder = { "Lado carcasa": 0, "Lado breaker": 1 };
    const motors = [...new Map(rows.map(row => [row.motor, row])).values()]
        .sort((left, right) => (sideOrder[left.side] ?? 2) - (sideOrder[right.side] ?? 2)
            || `${left.address}\u0000${left.display_name}`.localeCompare(`${right.address}\u0000${right.display_name}`));
    const values = new Map(rows.map(row => [`${row.motor}\u0000${row.machine}`, row]));
    const matrixValues = motors.flatMap(motor => machines.map(machine => values.get(`${motor.motor}\u0000${machine}`)));
    const reportedRows = matrixValues.filter(row => row?.value === "0" || row?.value === "1");
    const enabled = reportedRows.filter(row => row.enabled).length;
    const disabled = reportedRows.length - enabled;
    elements.hyperdriveDetail.textContent = hyperdrive.detail || "Estado de parámetros APS por máquina";
    if (elements.hyperdriveUpdated) {
        elements.hyperdriveUpdated.textContent = hyperdrive.updated_at
            ? formatDateTime(`${hyperdrive.updated_at.replace(" ", "T")}Z`)
            : "Sin datos";
    }
    elements.hyperdriveEnabled.textContent = formatNumber(enabled);
    elements.hyperdriveDisabled.textContent = formatNumber(disabled);
    const total = reportedRows.length;
    elements.hyperdriveEnabledPercent.textContent = total ? `${Math.round(enabled * 100 / total)}%` : "0%";
    elements.hyperdriveDisabledPercent.textContent = total ? `${Math.round(disabled * 100 / total)}%` : "0%";
    elements.hyperdriveHead.innerHTML = `<tr><th>Dirección</th><th>Nombre Hiperdrive</th>${machines.map(machine => `<th>${escapeHtml(machine)}</th>`).join("")}</tr>`;
    let currentSide = "";
    elements.hyperdriveRows.innerHTML = motors.map(motor => {
        const sideHeading = motor.side !== currentSide
            ? (currentSide = motor.side, `<tr class="hyperdrive-side"><th colspan="${machines.length + 2}">${escapeHtml(motor.side)}</th></tr>`)
            : "";
        const valuesByMachine = machines.map(machine => {
            const value = values.get(`${motor.motor}\u0000${machine}`);
            if (!value || (value.value !== "0" && value.value !== "1")) return '<td class="hyperdrive-na">N/A</td>';
            return `<td class="hyperdrive-value ${value.enabled ? "enabled" : "disabled"}">${escapeHtml(value.value)}</td>`;
        }).join("");
        return `${sideHeading}<tr><th class="hyperdrive-address">${escapeHtml(motor.address)}</th><th>${escapeHtml(motor.display_name)}</th>${valuesByMachine}</tr>`;
    }).join("");
    elements.hyperdriveEmpty.hidden = rows.length > 0;
}

/** Copia el reporte Hiperdrive como PNG de alta resolución al portapapeles. */
async function copyHyperdriveImage() {
    const originalContent = elements.copyHyperdriveImage.innerHTML;
    elements.copyHyperdriveImage.disabled = true;
    elements.copyHyperdriveImage.innerHTML = '<i data-lucide="loader-circle"></i> Copiando...';
    window.lucide?.createIcons();
    try {
        const table = elements.hyperdriveCapture.querySelector(".hyperdrive-table");
        const width = Math.max(elements.hyperdriveCapture.clientWidth, table.scrollWidth + 2);
        const image = await captureReportImage(elements.hyperdriveCapture, {
            width,
            onclone: clonedDocument => {
                const capture = clonedDocument.querySelector("#hyperdriveCapture");
                capture.style.width = `${width}px`;
                capture.querySelector(".hyperdrive-table-wrap").style.overflow = "visible";
            },
        });
        try {
            if (await copyCapturedImage(image)) {
                showToast("Imagen HD del reporte Hiperdrive copiada al portapapeles.");
            } else {
                downloadCapturedImage(image, `reporte-hiperdrive-${localIsoDate()}.png`);
                showToast("El navegador no permite copiar imágenes desde HTTP; se descargó el PNG.");
            }
        } catch (error) {
            downloadCapturedImage(image, `reporte-hiperdrive-${localIsoDate()}.png`);
            showToast("El portapapeles fue bloqueado; se descargó el PNG del reporte.");
        }
    } catch (error) {
        showToast(`No se pudo generar la imagen: ${error.message}`, true);
    } finally {
        elements.copyHyperdriveImage.disabled = false;
        elements.copyHyperdriveImage.innerHTML = originalContent;
        window.lucide?.createIcons();
    }
}

