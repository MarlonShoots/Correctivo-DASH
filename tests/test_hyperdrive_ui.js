const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function createDashboard() {
    const nodes = new Map();
    const document = {
        querySelector(selector) {
            if (!nodes.has(selector)) nodes.set(selector, { innerHTML: "original" });
            return nodes.get(selector);
        },
        createElement() {
            return { textContent: "", get innerHTML() { return this.textContent.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"); } };
        },
        addEventListener() {},
    };
    const context = vm.createContext({ document, window: {}, Date });
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../static/app.js"), "utf8"), context);
    const capture = nodes.get("#hyperdriveCapture");
    capture.clientWidth = 390;
    capture.querySelector = () => ({ scrollWidth: 1200 });
    const image = { type: "image/png" };
    const result = { context, nodes, image, messages: [] };
    context.captureReportImage = async (element, options) => {
        assert.equal(element, capture);
        result.options = options;
        return image;
    };
    context.showToast = message => result.messages.push(message);
    context.downloadCapturedImage = (blob, filename) => { result.download = { blob, filename }; };
    return result;
}

test("autor SAP muestra nombre y usuario o solo usuario sin coincidencia", () => {
    const { context } = createDashboard();
    assert.match(context.renderSapAuthor({ author: "AC12345", author_name: "Nombre <Prueba>" }), /Nombre &lt;Prueba&gt;/);
    assert.match(context.renderSapAuthor({ author: "AC12345", author_name: "Nombre Prueba" }), /AC12345/);
    assert.equal(context.renderSapAuthor({ author: "AC12345", author_name: "" }), '<span class="table-primary">AC12345</span>');
});

test("las órdenes del dashboard muestran trabajo en minutos y conservan N/D", () => {
    const { context, nodes } = createDashboard();
    context.document.querySelectorAll = () => [];
    context.filteredSap = () => [
        { sap_order: "1", work: 2, work_reported: true },
        { sap_order: "2", work: 0, work_reported: 0 },
    ];
    context.shiftColors = () => ({});
    context.renderSapAssignmentNotice = () => {};
    context.renderSapAuthor = () => "";
    context.renderCircumstance = () => "";
    context.renderOrderApsTime = () => "";
    vm.runInContext("state.data = {}", context);
    context.renderSap();
    assert.match(nodes.get("#sapRows").innerHTML, /class="work-cell">120<\/td>/);
    assert.match(nodes.get("#sapRows").innerHTML, /class="work-cell">N\/D<\/td>/);
});

test("el trabajo acumulado del dashboard se muestra en minutos", () => {
    const { context, nodes } = createDashboard();
    context.filteredSap = () => [{ work: 2 }, { work: 0.5 }];
    context.filteredRedtags = () => [];
    context.filteredTechnicianClosures = () => ({});
    context.renderShiftPerformance = () => {};
    vm.runInContext("state.data = { metrics: { redtags_by_shift: {}, redtags_closed: 0, redtags_open: 0 } }", context);
    context.renderMetrics();
    assert.equal(nodes.get("#sapWork").textContent, "150");
    assert.match(nodes.get("#sapWorkDetail").textContent, /Minutos/);
});

test("el estado alerta cuando faltan cierres REDTAG", () => {
    const { context, nodes } = createDashboard();
    vm.runInContext(`state.data = { sources: {
        oee: { status: "local", detail: "APS" },
        redtag: { status: "unavailable", detail: "Sin cierres" },
        redtag_assignments: { status: "local", detail: "Asignaciones" }
    } }`, context);
    context.renderSource();
    assert.match(nodes.get(".source-strip").className, /warning/);
    assert.match(nodes.get("#sourceDetail").textContent, /REDTAG cierres: No disponible o incompleta/);
});

test("las métricas REDTAG no presentan ausencia de datos como cero", () => {
    const { context, nodes } = createDashboard();
    context.filteredSap = () => [];
    context.filteredRedtags = () => [];
    context.filteredTechnicianClosures = () => ({});
    context.renderShiftPerformance = () => {};
    vm.runInContext(`state.data = {
        sources: { redtag: { status: "unavailable" } },
        metrics: { redtags_by_shift: {}, redtags_closed: 0, redtags_open: 0 }
    }`, context);
    context.renderMetrics();
    assert.equal(nodes.get("#redtagCount").textContent, "N/D");
    assert.equal(nodes.get("#redtagDailyCount").textContent, "N/D");
});

test("una tarjeta REDTAG conserva su aviso sin asignar una orden fuera de TBM", () => {
    const { context, nodes } = createDashboard();
    context.filteredRedtags = () => [{
        tag_number: "R1", shift: "A", sap_notification: "42", sap_order: "",
        sap_order_excluded: true, machine: "HF101", technician: "T",
        closed_at: "2026-07-22 08:00:00",
    }];
    context.shiftColors = () => ({});
    vm.runInContext("state.data = {}", context);
    context.renderRedtags();
    assert.match(nodes.get("#redtagRows").innerHTML, /Orden fuera de TBM/);
    assert.doesNotMatch(nodes.get("#redtagRows").innerHTML, /Orden sin asignar/);
});

test("reporte de turno incluye Work y distingue datos REDTAG no disponibles", () => {
    const { context, nodes } = createDashboard();
    context.document.querySelector("#shiftReportShift").style = { setProperty() {} };
    context.shiftColors = () => ({});
    context.fitShiftReportToViewport = () => {};
    context.reportData = {
        date: "2026-11-18",
        redtags: [],
        sources: { redtag: { status: "unavailable" } },
        sap_shift_breakdown: { A: { source_shift: "Tarde" } },
        sap_orders: [
            { sap_shift: "Tarde", sap_order: "1", work: 0.5, work_reported: 1 },
            { sap_shift: "Tarde", sap_order: "2", work: 0, work_reported: 0 },
        ],
    };
    vm.runInContext('state.activeSapShift = "Tarde"; state.data = reportData', context);
    context.renderShiftReport(context.reportData);
    const report = nodes.get("#shiftReportContent").innerHTML;
    assert.match(report, /<th>Work min<\/th>/);
    assert.match(report, /<td>30<\/td>/);
    assert.match(report, /<td>N\/D<\/td>/);
    assert.match(report, /REDTAG cerradas<\/span><strong>N\/D<\/strong>/);
});

test("reporte muestra fecha real de exportación en Chile y advierte si no está disponible", () => {
    const { context, nodes } = createDashboard();
    context.document.querySelector("#shiftReportShift").style = { setProperty() {} };
    context.shiftColors = () => ({});
    context.fitShiftReportToViewport = () => {};
    context.reportData = {
        date: "2026-11-18", redtags: [], sap_orders: [],
        sap_export: { status: "ok", started_at: "2026-11-19T02:28:00Z", synced_at: "2026-11-19T02:30:00Z" },
    };
    vm.runInContext('state.activeSapShift = "Tarde"; state.data = reportData', context);
    context.renderShiftReport(context.reportData);
    assert.match(nodes.get("#shiftReportContent").innerHTML, /Última exportación de datos: 18\/11\/26, 23:28 \(inicio\)/);
    context.reportData.sap_export.started_at = null;
    context.renderShiftReport(context.reportData);
    assert.match(nodes.get("#shiftReportContent").innerHTML, /18\/11\/26, 23:30 \(fin; inicio no registrado\)/);
    context.reportData.sap_export = { status: "failed", synced_at: null };
    context.renderShiftReport(context.reportData);
    assert.match(nodes.get("#shiftReportContent").innerHTML, /N\/D \(último intento fallido o incompleto\)/);
    context.reportData.sap_export = { status: "unavailable", synced_at: null };
    context.renderShiftReport(context.reportData);
    assert.match(nodes.get("#shiftReportContent").innerHTML, /Última exportación de datos: N\/D/);
});

test("ranking APS muestra ocho por defecto o todas las máquinas seleccionadas en orden", () => {
    const { context } = createDashboard();
    const stations = Array.from({ length: 24 }, (_, index) => ({ name: `HF${index + 101}`, minutes: 24 - index }));
    const names = stations.map(station => station.name);
    assert.equal(context.selectBreakdownStations(stations, [], 24).length, 8);
    assert.equal(context.selectBreakdownStations(stations, names, 24).length, 8);
    assert.deepEqual(Array.from(context.selectBreakdownStations(stations, [names[10], names[1]], 24), station => station.name), [names[1], names[10]]);
    assert.equal(context.selectBreakdownStations(stations, names.slice(0, 12), 24).length, 12);
    assert.equal(context.selectBreakdownStations(stations, ["HF999"], 24).length, 0);
});

test("selector APS muestra las 24 máquinas del catálogo aunque no tengan eventos", () => {
    const { context, nodes } = createDashboard();
    context.machines = Array.from({ length: 24 }, (_, index) => `HF${index + 101}`);
    vm.runInContext("state.data = { aps_machines: machines }", context);
    context.renderMachineOffenderFilter();
    assert.equal((nodes.get("#machineOffendersOptions").innerHTML.match(/type="checkbox"/g) || []).length, 25);
    assert.equal(nodes.get("#machineOffendersSummary").textContent, "Todas");
});

test("gráficos APS renderizan el histórico y una selección de más de ocho máquinas", () => {
    const { context, nodes } = createDashboard();
    const chart = { innerHTML: "", querySelector: () => ({}), querySelectorAll: () => [] };
    const monthlyChart = nodes.get("#monthlyBreakdownBars");
    monthlyChart.querySelector = () => ({});
    monthlyChart.querySelectorAll = () => [];
    vm.runInContext('state.data = { date: "2026-11-01", oee_breakdown_history: [] }', context);
    context.renderMonthlyBreakdownChart({ minutes: 10, percent: 2 }, "2026-11", {});
    assert.match(monthlyChart.innerHTML, /viewBox="0 0 700 255"/);
    const names = Array.from({ length: 10 }, (_, index) => `HF${index + 101}`);
    context.renderBreakdownOffenders({ top_reasons: names.map((machine, index) => ({ machine, minutes: index + 1 })) }, "Mes", {
        title: {}, total: {}, container: chart, groupBy: row => row.machine, label: "Máquinas", detail: () => "", selectedNames: names, selectableCount: 24,
    });
    assert.match(chart.innerHTML, /min-width:873px/);
    assert.ok(chart.innerHTML.indexOf("HF110") < chart.innerHTML.indexOf("HF101"));
});

test("acumulado por máquina muestra todas las máquinas y respeta los filtros anuales", () => {
    const { context, nodes } = createDashboard();
    for (const selector of ["#annualSubsystemChart", "#annualMachineBreakdownChart"]) {
        const chart = nodes.get(selector);
        chart.querySelector = () => ({});
        chart.querySelectorAll = () => [];
    }
    const rows = Array.from({ length: 12 }, (_, index) => ({
        machine: `HF${index + 101}`, reason: "Sidewall Apply", minutes: index + 1, frequency: 1,
    }));
    context.history = [
        { selected_month: "2026-10", top_reasons: [{ machine: "HF101", reason: "Sidewall Apply", minutes: 200 }] },
        { selected_month: "2026-11", top_reasons: [...rows, { machine: "HF101", reason: "Otro", minutes: 100 }] },
    ];
    vm.runInContext(`state.data = { oee_breakdown_history: history };
        state.annualSubsystems = ["Sidewall Apply"]; state.annualMonths = ["2026-11"];`, context);
    context.renderAnnualSubsystemTrend();
    const chart = nodes.get("#annualMachineBreakdownChart");
    assert.equal((chart.innerHTML.match(/class="offender-point /g) || []).length, 12);
    assert.match(chart.innerHTML, /HF112/);
    assert.match(chart.innerHTML, /HF101/);
    assert.equal(nodes.get("#annualMachineBreakdownTotal").textContent, "78 min");
    assert.equal(nodes.get("#annualSubsystemTotal").textContent, "78 min");

    vm.runInContext('state.annualMachines = ["HF101"]; state.annualMonths = ["2026-10"]', context);
    context.renderAnnualSubsystemTrend();
    assert.equal((chart.innerHTML.match(/class="offender-point /g) || []).length, 1);
    assert.match(chart.innerHTML, /HF101/);
    assert.doesNotMatch(chart.innerHTML, /HF112/);
    assert.equal(nodes.get("#annualMachineBreakdownTotal").textContent, "200 min");
    assert.equal(nodes.get("#annualSubsystemTotal").textContent, "200 min");
});

test("acumulado por máquina informa cuando la selección no tiene datos", () => {
    const { context, nodes } = createDashboard();
    context.history = [
        { selected_month: "2026-10", top_reasons: [{ machine: "HF101", reason: "Otro", minutes: 5 }] },
        { selected_month: "2026-11", top_reasons: [{ machine: "HF101", reason: "Sidewall Apply", minutes: 10 }] },
    ];
    vm.runInContext(`state.data = { oee_breakdown_history: history };
        state.annualSubsystems = ["Sidewall Apply"]; state.annualMonths = ["2026-10"];`, context);
    context.renderAnnualSubsystemTrend();
    assert.match(nodes.get("#annualMachineBreakdownChart").innerHTML, /Sin cobros APS/);
    assert.equal(nodes.get("#annualMachineBreakdownTotal").textContent, "Sin datos");
});

test("una barra APS abre su detalle con el teclado", () => {
    const { context } = createDashboard();
    const handlers = {};
    const point = {
        dataset: { tooltip: "HF101" },
        classList: { add() {}, remove() {} },
        addEventListener(name, handler) { handlers[name] = handler; },
    };
    const tooltip = { classList: { add() {}, remove() {} } };
    const chart = { innerHTML: "", querySelector: () => tooltip, querySelectorAll: () => [point] };
    let detail;
    context.openChartDetail = value => { detail = value; };
    context.renderBreakdownOffenders({ top_reasons: [{ machine: "HF101", reason: "Sidewall", minutes: 25 }] }, "Anual", {
        title: {}, total: {}, container: chart, groupBy: row => row.machine, label: "Máquinas",
        detail: () => "", showAll: true,
    });
    let prevented = false;
    handlers.keydown({ key: "Enter", preventDefault() { prevented = true; } });
    assert.equal(prevented, true);
    assert.equal(detail.title, "HF101");
    assert.match(detail.value, /25 min/);
});

test("copia el PNG del reporte completo al portapapeles", async () => {
    const result = createDashboard();
    result.context.copyCapturedImage = async image => { assert.equal(image, result.image); return true; };
    await result.context.copyHyperdriveImage();
    assert.equal(result.options.width, 1202);
    assert.match(result.messages[0], /copiada al portapapeles/);
    assert.equal(result.download, undefined);
    assert.equal(result.nodes.get("#copyHyperdriveImage").disabled, false);
});

test("descarga el PNG si el navegador no permite copiar", async () => {
    const result = createDashboard();
    result.context.copyCapturedImage = async () => false;
    await result.context.copyHyperdriveImage();
    assert.equal(result.download.blob, result.image);
    assert.match(result.download.filename, /^reporte-hiperdrive-\d{4}-\d{2}-\d{2}\.png$/);
    assert.match(result.messages[0], /descargó el PNG/);
});

test("descarga el PNG si el portapapeles rechaza la escritura", async () => {
    const result = createDashboard();
    result.context.copyCapturedImage = async () => { throw new Error("denied"); };
    await result.context.copyHyperdriveImage();
    assert.equal(result.download.blob, result.image);
    assert.match(result.messages[0], /portapapeles fue bloqueado/);
});