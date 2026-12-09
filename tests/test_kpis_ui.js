const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function createDashboard(mockAps = true, oldTemplate = false) {
    const nodes = new Map();
    const listeners = new Map();
    const document = {
        querySelector(selector) {
            if (oldTemplate && selector === "#monthlyMttrDetail") return null;
            if (!nodes.has(selector)) nodes.set(selector, { value: "", textContent: "", handlers: {}, after() {}, contains() { return false; }, addEventListener(type, handler) { this.handlers[type] = handler; }, querySelector() { return { textContent: "" }; }, querySelectorAll() { return []; }, showModal() { this.open = true; }, close() { this.open = false; this.handlers.close?.(); }, style: { setProperty() {} }, setAttribute() {} });
            return nodes.get(selector);
        },
        createElement() {
            const node = { textContent: "", setAttribute() {} };
            nodes.set("#monthlyMttrDetail", node);
            return node;
        },
        addEventListener(type, handler) { listeners.set(type, handler); },
    };
    const context = vm.createContext({ document, URLSearchParams, Date, setTimeout, clearTimeout });
    const source = fs.readFileSync(path.join(__dirname, "../static/kpis.js"), "utf8");
    vm.runInContext(source, context);
    nodes.get("#sapOffendersStart").value = "2026-01-01";
    nodes.get("#sapOffendersEnd").value = "2026-01-31";
    context.renderSapOffenders = () => {};
    context.showToast = () => {};
    if (mockAps) context.loadApsBreakdown = async () => {};
    return { context, nodes, listeners };
}

test("Breakdown diario usa filtros independientes y muestra porcentaje y cobertura", async () => {
    const { context, nodes } = createDashboard();
    nodes.get("#sapDailyStart").value = "2026-02-01";
    nodes.get("#sapDailyEnd").value = "2026-02-02";
    let url = "";
    context.fetch = async requested => {
        url = requested;
        return { ok: true, json: async () => ({ machine_count: 2, days: [
            { date: "2026-02-01", percent: 2.5, minutes: 72, orders: 2, available: 1, unallocated: 1, midnight: 1 },
            { date: "2026-02-02", percent: null, minutes: null, orders: 0, available: 0 },
        ] }) };
    };
    await context.loadSapDailyBreakdown();
    assert.match(url, /sap-daily-breakdown\?start_date=2026-02-01&end_date=2026-02-02/);
    assert.match(nodes.get("#sapDailyChart").innerHTML, /01\/02\/2026.*2,50 %.*72 min.*1 de 2 avisos verificables/);
    assert.match(nodes.get("#sapDailyChart").innerHTML, />01\/02<\/text>/);
    assert.match(nodes.get("#sapDailyChart").innerHTML, /sin asignar por fecha de aviso: 1.*inicio 00:00 para revisión: 1/);
    assert.match(nodes.get("#sapDailyChart").innerHTML, /N\/D/);
    nodes.get("#sapDailyStart").value = "2026-02-03";
    await context.loadSapDailyBreakdown();
    assert.match(nodes.get("#sapDailyChart").textContent, /período válido/);
});

test("Breakdown diario ignora respuestas de un rango anterior", async () => {
    const { context, nodes } = createDashboard();
    nodes.get("#sapDailyStart").value = "2026-02-01";
    nodes.get("#sapDailyEnd").value = "2026-02-02";
    const pending = [];
    context.fetch = () => new Promise(resolve => pending.push(resolve));
    const first = context.loadSapDailyBreakdown();
    nodes.get("#sapDailyStart").value = "2026-02-02";
    const second = context.loadSapDailyBreakdown();
    const response = date => ({ ok: true, json: async () => ({ machine_count: 1, days: [
        { date, percent: 1, minutes: 14.4, orders: 1, available: 1 },
    ] }) });
    pending[1](response("2026-02-02"));
    await second;
    pending[0](response("2026-02-01"));
    await first;
    assert.match(nodes.get("#sapDailyChart").innerHTML, /02\/02\/2026/);
    assert.doesNotMatch(nodes.get("#sapDailyChart").innerHTML, /01\/02\/2026/);
});

test("MTTR funciona con una plantilla anterior en el servidor activo", () => {
    const { context, nodes } = createDashboard(true, true);
    context.clearMttr("Cargando");
    assert.equal(nodes.get("#monthlyMttrDetail").id, "monthlyMttrDetail");
});

test("punto MTTR muestra los tres incidentes mayores del turno y permite teclado", () => {
    const { context, nodes } = createDashboard();
    const chart = nodes.get("#monthlyMttrChart");
    const points = [0, 1].map(() => ({
        dataset: {}, handlers: {}, attributes: {},
        addEventListener(type, handler) { this.handlers[type] = handler; },
        setAttribute(name, value) { this.attributes[name] = value; },
    }));
    chart.querySelector = () => ({ classList: { add() {}, remove() {} } });
    chart.querySelectorAll = () => points;
    vm.runInContext(`state.data = {
        start_date: "2026-08-01", end_date: "2026-08-02",
        orders: [
            { sap_order: "1", shift: "A", downtime: 10, description: "Menor" },
            { sap_order: "2", shift: "A", downtime: 100, description: "<Falla>", machine: "HF101", occurred_at: "01/08/2026 08:00" },
            { sap_order: "0002", shift: "A", downtime: 99, description: "Duplicada" },
            { sap_order: "3", shift: "A", downtime: 80, description: "Segunda", subsystem: "HF102-000100 - LATERAL" },
            { sap_order: "4", shift: "A", downtime: 60, description: "Tercera", machine: "HF103", subsystem: "HF103" },
            { sap_order: "5", shift: "A", downtime: 0, description: "Sin parada" },
            { sap_order: "6", shift: "B", downtime: 500, description: "Otro turno" }
        ],
        sap_offenders: [
            { station: "LATERAL - <CUCHILLO>", orders: [{ sap_order: "0002" }] },
            { station: "OTRO TURNO", orders: [{ sap_order: "6" }] }
        ],
        mttr_rankings: { period: { start_date: "2026-08-01", end_date: "2026-08-02", shifts: [
            { shift: "A", rank: 1, mttr_minutes: 50, orders_with_downtime: 5, downtime_minutes: 349 },
            { shift: "B", rank: 2, mttr_minutes: 500, orders_with_downtime: 1, downtime_minutes: 500 }
        ] } }
    }`, context);
    context.renderMttrRankings();
    assert.match(chart.innerHTML, /role="button"[^>]*Ver incidentes/);
    points[0].handlers.click();
    const detail = nodes.get("#monthlyMttrDetail").innerHTML;
    assert.match(detail, /Turno A/);
    assert.match(detail, /Parte objeto/);
    assert.match(detail, /LATERAL - &lt;CUCHILLO&gt;[\s\S]*HF102-000100 - LATERAL[\s\S]*Sin identificar/);
    assert.doesNotMatch(detail, /Falla|Duplicada|Menor|Segunda|Tercera|Sin parada|Otro turno|OTRO TURNO/);
    assert.equal(points[0].attributes["aria-pressed"], "true");
    let prevented = false;
    points[1].handlers.keydown({ key: "Enter", preventDefault() { prevented = true; } });
    assert.equal(prevented, true);
    assert.match(nodes.get("#monthlyMttrDetail").innerHTML, /Turno B[\s\S]*OTRO TURNO/);
    assert.equal(points[0].attributes["aria-pressed"], "false");
    context.clearMttr("Cargando");
    assert.equal(nodes.get("#monthlyMttrDetail").textContent, "");
});

test("selector de sistemas ordena alfabéticamente sin cambiar la selección ni el ranking", () => {
    const { context } = createDashboard();
    vm.runInContext(`systemComparison = {
        select: {}, selected: "LATERAL",
        data: { systems: [{ name: "LATERAL" }, { name: "BP10" }, { name: "BANDA" }, { name: "BP2" }] }
    }`, context);
    context.renderSystemComparisonOptions();
    assert.match(vm.runInContext("systemComparison.select.innerHTML", context), /BANDA[\s\S]*BP2[\s\S]*BP10[\s\S]*LATERAL/);
    assert.equal(vm.runInContext("systemComparison.select.value", context), "LATERAL");
    assert.equal(vm.runInContext("systemComparison.data.systems[0].name", context), "LATERAL");
});

test("comparación suma paradas por sistema y turno sin duplicar ni atribuir casos ambiguos", () => {
    const { context } = createDashboard();
    const data = {
        orders: [
            { sap_order: "1", shift: "A", downtime: 30 },
            { sap_order: "0001", shift: "A", downtime: 30 },
            { sap_order: "2", shift: "B", downtime: 20 },
            { sap_order: "3", shift: "C", downtime: 15 },
            { sap_order: "4", shift: "A", downtime: 10 },
            { sap_order: "5", shift: "D", downtime: 12 },
            { sap_order: "6", shift: "B", downtime: 12 },
            { sap_order: "7", shift: "D", downtime: 8 },
            { sap_order: "7", shift: "C", downtime: 8 },
            { sap_order: "", shift: "A", downtime: 4 },
            { sap_order: "8", shift: "A", downtime: 0 },
        ],
        sap_offenders: [
            { station: "LATERAL - CUCHILLO", orders: [
                { sap_order: "1", notification: "101" }, { sap_order: "2", notification: "102" },
                { sap_order: "4", notification: "104" }, { sap_order: "5", notification: "105" },
                { sap_order: "6", notification: "105" }, { sap_order: "7", notification: "107" },
            ] },
            { station: "BANDA", orders: [{ sap_order: "3", notification: "103" }, { sap_order: "4", notification: "104" }] },
        ],
    };
    const result = context.calculateSystemComparison(data);
    assert.equal(result.total, 8);
    assert.equal(result.missing, 1);
    assert.equal(result.ambiguous, 4);
    assert.equal(result.systems.length, 2);
    assert.equal(result.systems[0].name, "LATERAL - CUCHILLO");
    assert.deepEqual({ ...result.systems[0].shifts }, { A: 30, B: 20, C: 0, D: 0 });
    assert.deepEqual({ ...result.systems[1].shifts }, { A: 0, B: 0, C: 15, D: 0 });
});

test("comparación respeta rangos independientes, ignora respuestas antiguas y limpia errores", async () => {
    const { context } = createDashboard();
    vm.runInContext(`systemComparison = {
        start: { value: "2026-02-01" }, end: { value: "2026-02-02" },
        select: {}, chart: {}, coverage: {},
        request: 0, data: null, selected: ""
    }`, context);
    const pending = [];
    context.fetch = url => new Promise(resolve => pending.push({ url, resolve }));
    const first = context.loadSystemComparison();
    vm.runInContext('systemComparison.start.value = "2026-03-01"; systemComparison.end.value = "2026-03-02"', context);
    const second = context.loadSystemComparison();
    const response = (name, minutes) => ({ ok: true, json: async () => ({
        orders: [{ sap_order: "1", shift: "A", downtime: minutes }],
        sap_offenders: [{ station: name, orders: [{ sap_order: "1", notification: "100" }] }],
    }) });
    assert.match(pending[0].url, /start_date=2026-02-01&end_date=2026-02-02/);
    assert.match(pending[1].url, /start_date=2026-03-01&end_date=2026-03-02/);
    pending[1].resolve(response("LATERAL - <CUCHILLO>", 30));
    await second;
    pending[0].resolve(response("ANTERIOR", 90));
    await first;
    assert.equal(vm.runInContext("systemComparison.selected", context), "LATERAL - <CUCHILLO>");
    assert.match(vm.runInContext("systemComparison.chart.innerHTML", context), /LATERAL - &lt;CUCHILLO&gt;[\s\S]*Turno A[\s\S]*30 min[\s\S]*Turno D[\s\S]*0 min/);
    vm.runInContext('systemComparison.start.value = "2026-04-03"; systemComparison.end.value = "2026-04-01"', context);
    await context.loadSystemComparison();
    assert.equal(vm.runInContext("systemComparison.data", context), null);
    assert.match(vm.runInContext("systemComparison.chart.textContent", context), /período válido/);
});

test("APS y SAP usan el rango de Breakdown y APS no oculta una falla SAP", async () => {
    const { context, nodes } = createDashboard(false);
    nodes.get("#breakdownStart").value = "2026-02-01";
    nodes.get("#breakdownEnd").value = "2026-02-02";
    const queries = [];
    context.fetch = async url => {
        queries.push(url);
        if (url.startsWith("/api/kpis/aps-breakdown?")) return { ok: true, json: async () => ({ start_date: "2026-02-01", end_date: "2026-02-02", percent: 3.94, minutes: 120 }) };
        return { ok: false, json: async () => ({ error: "SAP no disponible" }) };
    };
    await context.loadBreakdown();
    assert.equal(queries.length, 2);
    assert.ok(queries.every(url => url.includes("start_date=2026-02-01&end_date=2026-02-02")));
    assert.equal(nodes.get("#apsBreakdownPercent").textContent, "3,94 %");
    assert.equal(nodes.get("#sapBreakdownPercent").textContent, "N/D");
});

test("APS ignora respuestas antiguas y muestra N/D si falta información", async () => {
    const { context, nodes } = createDashboard(false);
    const pending = [];
    context.fetch = () => new Promise(resolve => pending.push(resolve));
    vm.runInContext("state.breakdownRequest = 1", context);
    const first = context.loadApsBreakdown(new URLSearchParams(), 1);
    vm.runInContext("state.breakdownRequest = 2", context);
    const second = context.loadApsBreakdown(new URLSearchParams(), 2);
    const response = percent => ({ ok: true, json: async () => ({ start_date: "2026-02-01", end_date: "2026-02-02", percent, minutes: 10 }) });
    pending[1](response(2));
    await second;
    pending[0](response(8));
    await first;
    assert.equal(nodes.get("#apsBreakdownPercent").textContent, "2,00 %");
    context.fetch = async () => ({ ok: false, json: async () => ({ error: "APS no disponible" }) });
    await context.loadApsBreakdown(new URLSearchParams(), 2);
    assert.equal(nodes.get("#apsBreakdownPercent").textContent, "N/D");
    assert.equal(nodes.get("#apsBreakdownStatus").textContent, "APS no disponible");
});

test("APS identifica las capturas históricas y su fecha", async () => {
    const { context, nodes } = createDashboard(false);
    vm.runInContext("state.breakdownRequest = 1", context);
    context.fetch = async () => ({ ok: true, json: async () => ({
        start_date: "2026-02-01", end_date: "2026-02-02", percent: 2, minutes: 10,
        source: "aps_guardado", updated_at: "2026-02-03 11:00:00",
    }) });
    await context.loadApsBreakdown(new URLSearchParams(), 1);
    assert.match(nodes.get("#apsBreakdownStatus").textContent, /SQLite.*primera consulta a APS/);
});

test("tiempos SAP muestran minutos enteros", () => {
    const { context } = createDashboard();
    assert.equal(context.formatSapMinutes(39.45), "39");
    assert.equal(context.formatSapMinutes(54), "54");
    assert.equal(context.formatSapMinutes(0), "0");
});

test("breakdown agrupa todos los subsistemas por estación padre y conserva los no identificados", () => {
    const { context } = createDashboard();
    const result = context.calculateSapBreakdown({
        start_date: "2026-02-01", end_date: "2026-02-02", sap_machines: ["HF101", "HF102"],
        sap_stations: ["LATERAL", "COJIN", "ROBOT", "BREAKER B"],
        sap_offenders: [
            { machine: "HF101", station: "LATERAL - CORTADOR", minutes: 144 },
            { machine: "HF102", station: "COJIN", minutes: 72 },
            { machine: "HF102", station: "ROBOT - GRIPPER", minutes: 20 },
            { machine: "HF102", station: "robot - SENSOR", minutes: 10 },
            { machine: "HF102", station: "", minutes: 6 },
            { machine: "", station: "BANDA", minutes: 10 },
        ],
    });
    assert.equal(result.areaBasis, 5760);
    assert.equal(result.minutes, 252);
    assert.equal(result.percent, 4.375);
    assert.equal(result.machines[0].percent, 5);
    assert.equal(result.stations.find(item => item.name === "Lateral").percent, 2.5);
    assert.equal(result.stations.find(item => item.name === "Cojin").percent, 1.25);
    assert.equal(result.stations.find(item => item.name === "Robot").minutes, 30);
    assert.equal(result.stations.find(item => item.name === "Breaker b").minutes, 0);
    assert.equal(result.unclassifiedStationMinutes, 6);
    assert.equal(result.unassignedMachineMinutes, 10);
    assert.equal(result.stations.find(item => item.name === "Sin identificar").minutes, 6);
    const stationTotal = result.stations.reduce((sum, item) => sum + item.percent, 0);
    const machineAverage = result.machines.reduce((sum, item) => sum + item.percent, 0) / result.machines.length;
    assert.equal(stationTotal, result.percent);
    assert.equal(machineAverage, result.percent);
});

test("sin identificar aparece en el gráfico general, paleta y cruce por máquina", () => {
    const { context, nodes } = createDashboard();
    vm.runInContext(`state.breakdownData = {
        start_date: "2026-02-01", end_date: "2026-02-01", sap_machines: ["HF206", "HF207"],
        sap_stations: ["BANDA"], sap_offenders: [
            { machine: "HF206", station: "", minutes: 22.25 },
            { machine: "HF207", station: "", minutes: 7.75 },
            { machine: "HF206", station: "BANDA", minutes: 15 }
        ], sap_offenders_coverage: { total: 3, available: 3 }
    }`, context);
    context.renderSapBreakdown();
    assert.match(nodes.get("#sapBreakdownStations").innerHTML, /data-key=""[^]*?Sin identificar[^]*?1,04 %/);
    assert.match(nodes.get("#breakdownStationOptions").innerHTML, /Sin identificar/);
    context.selectBreakdownCross("stations", "");
    assert.match(nodes.get("#sapBreakdownMachines").innerHTML, /HF206[^]*?0,77 %/);
    assert.match(nodes.get("#sapBreakdownMachines").innerHTML, /HF207[^]*?0,27 %/);
    context.selectBreakdownCross("machines", "HF206");
    assert.match(nodes.get("#sapBreakdownStations").innerHTML, /Sin identificar[^]*?1,55 %/);
    context.selectBreakdownItems("stations", true);
    assert.match(nodes.get("#sapBreakdownStations").innerHTML, /Sin identificar[^]*?1,04 %/);
});

test("último clic cruza gráficos en ambas direcciones y conserva las paletas", () => {
    const { context, nodes } = createDashboard();
    vm.runInContext(`state.breakdownData = {
        start_date: "2026-02-01", end_date: "2026-02-02", sap_machines: ["HF303", "HF304"],
        sap_stations: ["BANDA", "LATERAL"],
        sap_offenders: [
            { machine: "HF303", station: "BANDA - CORTE", minutes: 72 },
            { machine: "HF303", station: "banda - rodillo", minutes: 36 },
            { machine: "HF303", station: "LATERAL - GUIA", minutes: 18 },
            { machine: "HF303", station: "", minutes: 18 },
            { machine: "HF304", station: "LATERAL", minutes: 500 }
        ],
        sap_offenders_coverage: { total: 5, available: 5 }
    }; state.selectedBreakdownStations = new Set(["Banda"]); state.selectedBreakdownMachines = new Set(["HF303"])`, context);
    const result = vm.runInContext("calculateSapBreakdown(state.breakdownData)", context);
    const machine = result.machines.find(item => item.name === "HF303");
    assert.equal(machine.percent, 5);
    assert.equal(machine.stations.reduce((sum, item) => sum + item.minutes, 0), machine.minutes);
    assert.equal(machine.stations.reduce((sum, item) => sum + item.percent, 0), machine.percent);
    assert.equal(machine.stations.find(item => item.name === "Banda").percent, 3.75);
    assert.equal(machine.stations.find(item => item.name === "Sin identificar").percent, 0.625);
    context.renderSapBreakdown();
    assert.doesNotMatch(nodes.get("#sapBreakdownBasis").textContent, /sin redondeo por motivo APS/);
    assert.match(nodes.get("#sapBreakdownMachines").innerHTML, /<button[^>]+data-key="HF303"/);
    context.selectBreakdownCross("machines", "HF303");
    assert.match(nodes.get("#sapBreakdownStationCaption").textContent, /HF303 · total 5,00 %/);
    assert.match(nodes.get("#sapBreakdownStations").innerHTML, /Banda[\s\S]*?3,75 %/);
    assert.match(nodes.get("#sapBreakdownStations").innerHTML, /Lateral[\s\S]*?0,63 %/);
    assert.match(nodes.get("#sapBreakdownStations").innerHTML, /Sin identificar/);
    context.selectBreakdownCross("stations", "LATERAL");
    assert.match(nodes.get("#sapBreakdownMachineCaption").textContent, /Lateral · total 8,99 %/);
    assert.match(nodes.get("#sapBreakdownMachines").innerHTML, /HF304[\s\S]*?8,68 %/);
    assert.match(nodes.get("#sapBreakdownMachines").innerHTML, /HF303[\s\S]*?0,31 %/);
    assert.match(nodes.get("#sapBreakdownStations").innerHTML, /data-key="LATERAL" aria-pressed="true"/);
    context.selectBreakdownCross("machines", "HF304");
    assert.match(nodes.get("#sapBreakdownStationCaption").textContent, /HF304 · total 17,36 %/);
    assert.match(nodes.get("#sapBreakdownStations").innerHTML, /Lateral/);
    assert.doesNotMatch(nodes.get("#sapBreakdownStations").innerHTML, /Banda/);
    context.selectBreakdownCross("machines", "HF303");
    context.selectBreakdownCross("stations", "");
    assert.match(nodes.get("#sapBreakdownMachineCaption").textContent, /Sin identificar · total 0,31 %/);
    assert.match(nodes.get("#sapBreakdownMachines").innerHTML, /HF303[\s\S]*?0,31 %/);
    assert.doesNotMatch(nodes.get("#sapBreakdownMachines").innerHTML, /HF304/);
    context.selectBreakdownCross("machines", "HF304");
    vm.runInContext("state.breakdownData.sap_offenders[0].minutes = 144", context);
    context.renderSapBreakdown();
    assert.match(nodes.get("#sapBreakdownStationCaption").textContent, /HF304/);
    context.selectBreakdownItems("stations", true);
    assert.doesNotMatch(nodes.get("#sapBreakdownMachines").innerHTML, /HF304/);
    assert.match(nodes.get("#sapBreakdownStations").innerHTML, /Banda/);
    assert.equal(vm.runInContext("state.breakdownCross", context), null);
});

test("abrir paleta restablece selecciones y una máquina sin paradas no muestra valores anteriores", () => {
    const { context, nodes } = createDashboard();
    vm.runInContext(`state.breakdownData = {
        start_date: "2026-02-01", end_date: "2026-02-02", sap_machines: ["HF303"],
        sap_offenders: [], sap_offenders_coverage: { total: 1, available: 1 }
    }`, context);
    context.bindBreakdownFilter("machines");
    context.selectBreakdownCross("machines", "HF303");
    assert.match(nodes.get("#sapBreakdownStations").innerHTML, /Sin paradas confirmadas/);
    nodes.get("#breakdownMachineFilter").open = true;
    nodes.get("#breakdownMachineFilter").handlers.toggle();
    assert.equal(vm.runInContext("state.breakdownCross", context), null);
    assert.doesNotMatch(nodes.get("#sapBreakdownStations").innerHTML, /Sin paradas confirmadas/);
    context.selectBreakdownCross("machines", "HF303");
    context.selectBreakdownCross("machines", "HF303");
    assert.equal(vm.runInContext("state.breakdownCross", context), null);
});

test("breakdown no muestra cero cuando faltan detalles SAP", () => {
    const { context, nodes } = createDashboard();
    vm.runInContext(`state.breakdownData = {
        start_date: "2026-02-01", end_date: "2026-02-02",
        sap_machines: ["HF101"], sap_offenders: [],
        sap_offenders_coverage: { total: 3, available: 0 }
    }`, context);
    context.renderSapBreakdown();
    assert.equal(nodes.get("#sapBreakdownPercent").textContent, "N/D");
    assert.match(nodes.get("#sapBreakdownCoverage").textContent, /0 de 3/);
});

test("cobertura distingue equipo faltante de máquina fuera del catálogo", () => {
    const { context, nodes } = createDashboard();
    vm.runInContext(`state.breakdownData = {
        start_date: "2026-02-01", end_date: "2026-02-02", sap_machines: ["HF101"],
        sap_offenders: [{ machine: "HF101", minutes: 144 }, { machine: "HF101", equipment: "Sin equipo", minutes: 22.25 }, { machine: "", minutes: 3.5 }],
        sap_offenders_coverage: { total: 3, available: 3, without_equipment: 1, without_equipment_minutes: 22.25 }
    }`, context);
    context.renderSapBreakdown();
    assert.match(nodes.get("#sapBreakdownExcludedButton").textContent, /Sin equipo: 1; parada sin máquina o fuera del catálogo: 3,5 min/);
    assert.equal(nodes.get("#sapBreakdownExcludedButton").hidden, false);
    assert.equal(nodes.get("#sapBreakdownPercent").textContent, "5,77 %");
    const result = vm.runInContext("calculateSapBreakdown(state.breakdownData)", context);
    assert.equal(result.machines[0].minutes, 166.25);
    assert.equal(result.unclassifiedStationMinutes, 166.25);
});

test("detalle modal usa el rango Breakdown y muestra autor, aviso y parada sin duplicar", async () => {
    const { context, nodes } = createDashboard();
    vm.runInContext(`state.breakdownData = { start_date: "2026-02-01", end_date: "2026-02-02" }`, context);
    let url;
    context.fetch = async value => {
        url = value;
        return { ok: true, json: async () => ({ orders: [{
            sap_order: "7638500", notification: "1002086285", reason: "Sin equipo",
            description: "<falla>", circumstance: "detalle completo",
            author: "AC12345", author_name: "Nombre <Prueba>", minutes: 22.25,
            shared_notification: true, defect_type: "electrical", machine: "HF206", included: true,
        }] }) };
    };
    await context.showSapExcludedOrders();
    assert.equal(nodes.get("#sapExcludedDialog").open, true);
    assert.match(url, /sap-excluded-orders\?start_date=2026-02-01&end_date=2026-02-02/);
    const html = nodes.get("#sapExcludedContent").innerHTML;
    assert.match(html, /7638500/);
    assert.match(html, /1002086285/);
    assert.match(html, /Nombre &lt;Prueba&gt;/);
    assert.match(html, /AC12345/);
    assert.match(html, /&lt;falla&gt;/);
    assert.match(html, /detalle completo/);
    assert.match(html, /22,25 min/);
    assert.match(html, /HF206/);
    assert.match(html, /Incluida/);
    assert.match(html, /Aviso compartido, no suma nuevamente/);
});

test("detalle modal informa errores y descarta respuestas después de cerrar", async () => {
    const { context, nodes } = createDashboard();
    context.bindEvents();
    vm.runInContext(`state.breakdownData = { start_date: "2026-02-01", end_date: "2026-02-02" }`, context);
    context.fetch = async () => ({ ok: false, json: async () => ({ error: "No disponible" }) });
    await context.showSapExcludedOrders();
    assert.equal(nodes.get("#sapExcludedContent").textContent, "No disponible");
    nodes.get("#sapExcludedClose").handlers.click();
    let resolve;
    context.fetch = () => new Promise(done => { resolve = done; });
    const loading = context.showSapExcludedOrders();
    nodes.get("#sapExcludedCloseBottom").handlers.click();
    resolve({ ok: true, json: async () => ({ orders: [] }) });
    await loading;
    assert.equal(nodes.get("#sapExcludedDialog").open, false);
    assert.equal(nodes.get("#sapExcludedContent").textContent, "Cargando órdenes SAP...");
});

test("Escape cierra el modal de órdenes y cancela el comportamiento de otras librerías", () => {
    const { context, nodes, listeners } = createDashboard();
    context.bindEvents();
    nodes.get("#sapExcludedDialog").showModal();
    let prevented = false;
    listeners.get("keydown")({ key: "Escape", preventDefault() { prevented = true; } });
    assert.equal(nodes.get("#sapExcludedDialog").open, false);
    assert.equal(prevented, true);
});

test("breakdown admite rangos entre años y rechaza minutos inválidos", () => {
    const { context } = createDashboard();
    const result = context.calculateSapBreakdown({ start_date: "2025-12-31", end_date: "2026-01-01", sap_machines: ["HF101"], sap_offenders: [{ machine: "HF101", station: "BANDA", minutes: 144 }] });
    assert.equal(result.days, 2);
    assert.equal(result.percent, 5);
    assert.throws(() => context.calculateSapBreakdown({
        start_date: "2026-02-01", end_date: "2026-02-02", sap_machines: ["HF101"],
        sap_offenders: [{ machine: "HF101", minutes: -1 }],
    }), /minutos de parada SAP/);
});

test("breakdown precede ofensores y MTTR con sus filtros independientes", () => {
    const html = fs.readFileSync(path.join(__dirname, "../templates/kpis.html"), "utf8");
    const breakdown = html.indexOf('id="sapBreakdownHeading"');
    const metrics = html.indexOf('id="mttrTotal"');
    const mttr = html.indexOf('id="mttrHeading"');
    const ranking = html.indexOf('id="mttrRankingHeading"');
    const offenders = html.indexOf('id="sapOffendersHeading"');
    const machines = html.indexOf('id="sapMachinesHeading"');
    assert.ok(breakdown >= 0 && breakdown < offenders && offenders < machines && machines < mttr && mttr < metrics && metrics < ranking);
    for (const id of ["breakdownStart", "breakdownEnd", "mttrStart", "mttrEnd", "sapOffendersStart", "sapOffendersEnd"]) assert.match(html, new RegExp(`id="${id}"`));
    assert.doesNotMatch(html, /id="selectedMonth"|id="selectedDay"/);
});

test("una nueva consulta incorpora paradas exportadas sin recargar la página", async () => {
    const { context, nodes } = createDashboard();
    nodes.get("#breakdownStart").value = "2026-02-01";
    nodes.get("#breakdownEnd").value = "2026-02-02";
    let minutes = 72;
    context.fetch = async () => ({
        ok: true,
        json: async () => ({
            start_date: "2026-02-01", end_date: "2026-02-02", sap_machines: ["HF101"],
            sap_offenders: [{ machine: "HF101", station: "BANDA", minutes }],
            sap_offenders_coverage: { total: 1, available: 1, without_equipment: 0 },
        }),
    });
    await context.loadBreakdown();
    assert.equal(nodes.get("#sapBreakdownPercent").textContent, "2,50 %");
    minutes = 144;
    await context.loadBreakdown();
    assert.equal(nodes.get("#sapBreakdownPercent").textContent, "5,00 %");
});

test("refresco de Breakdown conserva valores y evita reconstruir gráficos sin cambios", async () => {
    const { context, nodes } = createDashboard(false);
    nodes.get("#breakdownStart").value = "2026-02-01";
    nodes.get("#breakdownEnd").value = "2026-02-02";
    const aps = { start_date: "2026-02-01", end_date: "2026-02-02", percent: 3, minutes: 120 };
    const sap = {
        start_date: "2026-02-01", end_date: "2026-02-02", sap_machines: ["HF101"],
        sap_offenders: [{ machine: "HF101", station: "BANDA", minutes: 72 }],
        sap_offenders_coverage: { total: 1, available: 1 },
    };
    const response = payload => ({ ok: true, json: async () => JSON.parse(JSON.stringify(payload)) });
    context.fetch = async url => response(url.includes("aps-breakdown") ? aps : sap);
    await context.loadBreakdown();
    context.selectBreakdownCross("machines", "HF101");
    const chart = nodes.get("#sapBreakdownMachines");
    let markup = chart.innerHTML;
    let renders = 0;
    Object.defineProperty(chart, "innerHTML", { get: () => markup, set: value => { renders += 1; markup = value; } });
    const status = nodes.get("#apsBreakdownStatus");
    let statusText = status.textContent;
    let statusUpdates = 0;
    Object.defineProperty(status, "textContent", { get: () => statusText, set: value => { statusUpdates += 1; statusText = value; } });
    chart.scrollTop = 42;
    const pending = new Map();
    context.fetch = url => new Promise(resolve => pending.set(url.includes("aps-breakdown") ? "aps" : "sap", resolve));
    const refresh = context.loadBreakdown({ background: true });
    assert.equal(nodes.get("#apsBreakdownPercent").textContent, "3,00 %");
    assert.equal(nodes.get("#sapBreakdownPercent").textContent, "2,50 %");
    assert.match(nodes.get("#sapBreakdownStationCaption").textContent, /HF101/);
    pending.get("aps")(response(aps));
    pending.get("sap")(response(sap));
    await refresh;
    assert.equal(renders, 0);
    assert.equal(statusUpdates, 0);
    assert.equal(chart.scrollTop, 42);

    let focused = false;
    const replacement = { dataset: { key: "HF101" }, focus(options) { focused = options.preventScroll; } };
    context.document.activeElement = { classList: { contains: () => true }, dataset: { key: "HF101" } };
    chart.contains = node => node === context.document.activeElement;
    chart.querySelectorAll = () => [replacement];
    sap.sap_offenders[0].minutes = 144;
    context.fetch = async url => response(url.includes("aps-breakdown") ? aps : sap);
    await context.loadBreakdown({ background: true });
    assert.equal(nodes.get("#sapBreakdownMinutes").textContent, "144 min");
    assert.equal(nodes.get("#sapBreakdownPercent").textContent, "5,00 %");
    assert.match(nodes.get("#sapBreakdownStationCaption").textContent, /HF101/);
    assert.equal(chart.scrollTop, 42);
    assert.equal(focused, true);
});

test("fallas de refresco identifican datos anteriores y la recuperación no reconstruye gráficos", async () => {
    const { context, nodes } = createDashboard(false);
    nodes.get("#breakdownStart").value = "2026-02-01";
    nodes.get("#breakdownEnd").value = "2026-02-02";
    const aps = { start_date: "2026-02-01", end_date: "2026-02-02", percent: 3, minutes: 120 };
    const sap = {
        start_date: "2026-02-01", end_date: "2026-02-02", sap_machines: ["HF101"],
        sap_offenders: [{ machine: "HF101", minutes: 72 }], sap_offenders_coverage: { total: 1, available: 1 },
    };
    const response = payload => ({ ok: true, json: async () => payload });
    context.fetch = async url => response(url.includes("aps-breakdown") ? aps : sap);
    await context.loadBreakdown();
    context.fetch = async () => ({ ok: false, json: async () => ({ error: "Servicio no disponible" }) });
    await context.loadBreakdown({ background: true });
    assert.equal(nodes.get("#apsBreakdownMinutes").textContent, "120 min");
    assert.equal(nodes.get("#sapBreakdownMinutes").textContent, "72 min");
    assert.match(nodes.get("#apsBreakdownStatus").textContent, /último resultado.*Servicio no disponible/);
    assert.match(nodes.get("#sapBreakdownCoverage").textContent, /último resultado/);
    let renders = 0;
    const originalRender = context.renderSapBreakdown;
    context.renderSapBreakdown = () => { renders += 1; originalRender(); };
    context.fetch = async url => response(url.includes("aps-breakdown") ? aps : sap);
    await context.loadBreakdown({ background: true });
    assert.equal(renders, 0);
    assert.match(nodes.get("#apsBreakdownStatus").textContent, /Consulta directa APS/);
    assert.match(nodes.get("#sapBreakdownCoverage").textContent, /Detalle SAP: 1 de 1/);
});

test("APS conserva sus datos aunque SAP falle y ambos se limpian al cambiar el rango", async () => {
    const { context, nodes } = createDashboard(false);
    nodes.get("#breakdownStart").value = "2026-02-01";
    nodes.get("#breakdownEnd").value = "2026-02-02";
    context.fetch = async url => url.includes("aps-breakdown")
        ? { ok: true, json: async () => ({ start_date: "2026-02-01", end_date: "2026-02-02", percent: 3, minutes: 120 }) }
        : { ok: false, json: async () => ({ error: "SAP no disponible" }) };
    await context.loadBreakdown();
    context.fetch = async () => ({ ok: false, json: async () => ({ error: "Servicio no disponible" }) });
    await context.loadBreakdown({ background: true });
    assert.equal(nodes.get("#apsBreakdownPercent").textContent, "3,00 %");
    assert.match(nodes.get("#apsBreakdownStatus").textContent, /último resultado/);
    nodes.get("#breakdownStart").value = "2026-02-02";
    context.fetch = () => new Promise(() => {});
    context.loadBreakdown({ background: true });
    assert.equal(nodes.get("#apsBreakdownPercent").textContent, "N/D");
    assert.equal(nodes.get("#sapBreakdownPercent").textContent, "N/D");
});

test("rangos Breakdown y MTTR consultan y actualizan sus datos independientemente", async () => {
    const { context, nodes } = createDashboard();
    nodes.get("#breakdownStart").value = "2025-12-31";
    nodes.get("#breakdownEnd").value = "2026-01-02";
    nodes.get("#mttrStart").value = "2026-02-05";
    nodes.get("#mttrEnd").value = "2026-02-08";
    const queries = [];
    context.fetch = async url => {
        const query = new URLSearchParams(url.split("?")[1]);
        queries.push([url.split("?")[0], query.get("start_date"), query.get("end_date")]);
        return { ok: true, json: async () => ({
            start_date: query.get("start_date"), end_date: query.get("end_date"),
            sap_machines: ["HF101"], sap_offenders: [], sap_offenders_coverage: { total: 1, available: 1 },
            orders: [], by_shift: {}, mttr_rankings: { period: { shifts: [], start_date: query.get("start_date"), end_date: query.get("end_date") } },
            hour_man_by_shift: { period: { shifts: [], start_date: query.get("start_date"), end_date: query.get("end_date") } },
        }) };
    };
    await context.loadBreakdown();
    await context.loadKpis();
    assert.deepEqual(queries, [["/api/kpis/sap-breakdown", "2025-12-31", "2026-01-02"], ["/api/kpis", "2026-02-05", "2026-02-08"]]);
    assert.equal(vm.runInContext("state.breakdownData.start_date", context), "2025-12-31");
    assert.equal(vm.runInContext("state.data.start_date", context), "2026-02-05");
    assert.match(nodes.get("#monthlyMttrTitle").textContent, /05 feb.*08 feb/);
    assert.match(nodes.get("#monthlyHourManTitle").textContent, /05 feb.*08 feb/);
});

test("respuestas obsoletas de Breakdown no reemplazan el rango nuevo y los errores limpian valores", async () => {
    const { context, nodes } = createDashboard();
    nodes.get("#breakdownStart").value = "2026-01-01";
    nodes.get("#breakdownEnd").value = "2026-01-02";
    const pending = [];
    context.fetch = () => new Promise(resolve => pending.push(resolve));
    const first = context.loadBreakdown();
    nodes.get("#breakdownStart").value = "2026-01-03";
    nodes.get("#breakdownEnd").value = "2026-01-04";
    const second = context.loadBreakdown();
    const response = start => ({ ok: true, json: async () => ({
        start_date: start, end_date: start, sap_machines: ["HF101"], sap_offenders: [],
        sap_offenders_coverage: { total: 1, available: 1 },
    }) });
    pending[1](response("2026-01-03"));
    await second;
    pending[0](response("2026-01-01"));
    await first;
    assert.equal(vm.runInContext("state.breakdownData.start_date", context), "2026-01-03");
    nodes.get("#breakdownStart").value = "2026-02-01";
    await context.loadBreakdown();
    assert.equal(nodes.get("#sapBreakdownPercent").textContent, "N/D");
    assert.equal(vm.runInContext("state.breakdownData", context), null);
});

test("MTTR ignora respuestas anteriores y limpia los datos ante un rango inválido", async () => {
    const { context, nodes } = createDashboard();
    nodes.get("#mttrStart").value = "2026-01-01";
    nodes.get("#mttrEnd").value = "2026-01-02";
    const pending = [];
    context.fetch = () => new Promise(resolve => pending.push(resolve));
    const first = context.loadKpis();
    nodes.get("#mttrStart").value = "2026-01-03";
    nodes.get("#mttrEnd").value = "2026-01-04";
    const second = context.loadKpis();
    const response = start => ({ ok: true, json: async () => ({
        start_date: start, end_date: start, orders: [], by_shift: {},
        mttr_rankings: { period: { shifts: [], start_date: start, end_date: start } },
        hour_man_by_shift: { period: { shifts: [], start_date: start, end_date: start } },
    }) });
    pending[1](response("2026-01-03"));
    await second;
    pending[0](response("2026-01-01"));
    await first;
    assert.equal(vm.runInContext("state.data.start_date", context), "2026-01-03");
    nodes.get("#mttrStart").value = "2026-02-01";
    await context.loadKpis();
    assert.equal(nodes.get("#mttrTotal").textContent, "N/D");
    assert.equal(vm.runInContext("state.data", context), null);
});

test("las paletas filtran cada gráfico sin modificar el total y conservan la selección al actualizar", () => {
    const { context, nodes } = createDashboard();
    vm.runInContext(`state.breakdownData = {
        start_date: "2026-02-01", end_date: "2026-02-02",
        sap_machines: ["HF101", "HF102", "HF103"], sap_stations: ["BANDA", "LATERAL", "ROBOT"],
        sap_offenders: [
            { machine: "HF101", station: "BANDA - CORTE", minutes: 144 },
            { machine: "HF102", station: "ROBOT - SENSOR", minutes: 72 }
        ],
        sap_offenders_coverage: { total: 2, available: 2, without_equipment: 0 }
    }`, context);
    context.renderSapBreakdown();
    const total = nodes.get("#sapBreakdownPercent").textContent;
    vm.runInContext(`state.selectedBreakdownMachines = new Set(["HF101", "HF103"]); state.selectedBreakdownStations = new Set(["Robot"])`, context);
    context.renderSapBreakdown();
    assert.match(nodes.get("#sapBreakdownMachines").innerHTML, /HF101/);
    assert.match(nodes.get("#sapBreakdownMachines").innerHTML, /HF103/);
    assert.doesNotMatch(nodes.get("#sapBreakdownMachines").innerHTML, /HF102/);
    assert.match(nodes.get("#sapBreakdownStations").innerHTML, /Robot/);
    assert.doesNotMatch(nodes.get("#sapBreakdownStations").innerHTML, /Banda/);
    assert.equal(nodes.get("#breakdownMachineSummary").textContent, "2 máquinas seleccionadas");
    assert.equal(nodes.get("#breakdownStationSummary").textContent, "1 estación seleccionada");
    assert.equal(nodes.get("#sapBreakdownPercent").textContent, total);
    vm.runInContext(`state.breakdownData.sap_offenders[0].minutes = 288`, context);
    context.renderSapBreakdown();
    assert.doesNotMatch(nodes.get("#sapBreakdownMachines").innerHTML, /HF102/);
    assert.doesNotMatch(nodes.get("#sapBreakdownStations").innerHTML, /Banda/);
    context.selectBreakdownItems("machines", false);
    assert.match(nodes.get("#sapBreakdownMachines").innerHTML, /Seleccione al menos/);
    context.selectBreakdownItems("machines", true);
    assert.match(nodes.get("#sapBreakdownMachines").innerHTML, /HF102/);
    assert.equal(nodes.get("#breakdownMachineSummary").textContent, "Todas las máquinas");
    assert.doesNotMatch(nodes.get("#sapBreakdownStations").innerHTML, /Banda/);
});

test("MTTR solo se refresca cuando cambia la versión SAP", async () => {
    const { context, listeners } = createDashboard();
    let tick, interval, calls = 0, breakdownCalls = 0, comparisonCalls = 0, version = 1;
    context.window = {};
    context.document.visibilityState = "visible";
    context.setInterval = (callback, delay) => { tick = callback; interval = delay; };
    context.initializeDateRange = () => {};
    context.setupSystemComparison = () => vm.runInContext("systemComparison = {}", context);
    context.loadSystemComparison = async () => { comparisonCalls += 1; };
    context.bindEvents = () => {};
    context.loadSapOffenders = () => {};
    context.loadKpis = async () => { calls += 1; vm.runInContext(`state.sapExportVersion = ${version}`, context); };
    context.loadBreakdown = () => { breakdownCalls += 1; };
    context.fetch = async () => ({ ok: true, json: async () => ({ version }) });
    listeners.get("DOMContentLoaded")();
    assert.equal(interval, 60000);
    assert.equal(comparisonCalls, 1);
    await context.checkSapExport();
    assert.equal(calls, 1);
    version = 2;
    await context.checkSapExport();
    assert.equal(calls, 2);
    assert.equal(comparisonCalls, 2);
    await context.checkSapExport();
    assert.equal(calls, 2);
    context.document.visibilityState = "hidden";
    tick();
    assert.equal(calls, 2);
    context.document.visibilityState = "visible";
    listeners.get("visibilitychange")();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(calls, 2);
    assert.equal(breakdownCalls, 2);
});

test("la tabla muestra el promedio de horas con decimales", () => {
    const { context, nodes } = createDashboard();
    vm.runInContext("state.data = { by_shift: { A: { orders_total: 1, mttr_minutes: 0, orders_with_downtime: 0, downtime_minutes: 0, effort_hours: 0.67, orders_with_work: 1 } } }", context);
    context.renderMttr();
    assert.match(nodes.get("#mttrRows").innerHTML, /class="work-cell">0,67<\/td>/);
});

test("etiqueta de elemento muestra conjunto, componente y codigo", () => {
    const { context } = createDashboard();
    assert.equal(context.formatSapOffenderName({ equipment: "051202", station: "PLATO DESCARGADOR - AMORTIGUADOR" }), "Plato descargador - amortiguador (051202)");
    assert.equal(context.formatSapOffenderName({ equipment: "051202", station: "" }), "051202");
});

test("totales SAP suman todos los equipos y muestran otros solo cuando existen", () => {
    const { context, nodes } = createDashboard();
    const offenders = Array.from({ length: 9 }, () => ({ electrical_minutes: 1.5, mechanical_minutes: 2, other_minutes: 0 }));
    context.renderSapOffenderTotals(offenders);
    assert.equal(nodes.get("#sapOffendersElectrical").textContent, "14 min");
    assert.equal(nodes.get("#sapOffendersMechanical").textContent, "18 min");
    assert.equal(nodes.get("#sapOffendersOtherGroup").hidden, true);
    offenders[8].other_minutes = 2.5;
    context.renderSapOffenderTotals(offenders);
    assert.equal(nodes.get("#sapOffendersOther").textContent, "3 min");
    assert.equal(nodes.get("#sapOffendersOtherGroup").hidden, false);
});

test("pareto agrupa equipos por máquina y respeta selección múltiple", () => {
    const { context } = createDashboard();
    const offenders = [
        { machine: "HF101", minutes: 20, orders: [{ sap_order: "1" }] },
        { machine: "HF101", minutes: 5, orders: [{ sap_order: "2" }] },
        { machine: "HF201", minutes: 40, orders: [{ sap_order: "3" }] },
        { machine: "", minutes: 100, orders: [] },
    ];
    const groups = context.groupSapOffendersByMachine(offenders, new Set(["HF101", "HF201"]));
    assert.deepEqual(JSON.parse(JSON.stringify(groups.map(group => [group.machine, group.minutes, group.orders.length]))), [["HF201", 40, 1], ["HF101", 25, 2]]);
    assert.equal(context.groupSapOffendersByMachine(offenders, new Set(["HF101"]))[0].minutes, 25);
    assert.equal(context.groupSapOffendersByMachine(offenders, new Set()).length, 0);
});

test("selector de equipos incluye todos los ofensores y permite búsqueda, ninguno y selección individual", () => {
    const { context, nodes } = createDashboard();
    context.offenders = Array.from({ length: 10 }, (_, index) => ({
        equipment: `L504-HF101-${String(index).padStart(6, "0")}`, machine: "HF101", station: `Estación ${index}`, minutes: 10 - index, orders: [],
    }));
    vm.runInContext("state.sapOffendersData = { sap_offenders: offenders }", context);
    context.renderSapEquipmentFilter();
    assert.equal((nodes.get("#sapEquipmentOptions").innerHTML.match(/type="checkbox"/g) || []).length, 10);
    nodes.get("#sapEquipmentSearch").value = "000009";
    context.renderSapEquipmentOptions();
    assert.equal((nodes.get("#sapEquipmentOptions").innerHTML.match(/type="checkbox"/g) || []).length, 1);
    context.selectSapEquipment(false);
    assert.equal(nodes.get("#sapEquipmentSummary").textContent, "0 equipos seleccionados");
    assert.match(nodes.get("#sapOffendersChart").innerHTML, /Sin paradas/);
    vm.runInContext("state.selectedSapEquipment.add('000009')", context);
    context.renderSapOffenderChart();
    assert.match(nodes.get("#sapOffendersChart").innerHTML, /Estación 9/i);
    context.selectSapEquipment(true);
    assert.equal(nodes.get("#sapEquipmentSummary").textContent, "Todos los equipos");
    assert.equal((nodes.get("#sapOffendersChart").innerHTML.match(/sap-offender-row/g) || []).length, 8);
});

test("equipos iguales suman paradas de distintas máquinas y conservan sus órdenes", () => {
    const { context, nodes } = createDashboard();
    context.offenders = [
        { equipment: "L504-HF101-123000", machine: "HF101", station: "Sistema stitchado", minutes: 20, electrical_minutes: 20, orders: [{ sap_order: "1", minutes: 20 }] },
        { equipment: "L504-HF201-123000", machine: "HF201", station: "Sistema stitchado", minutes: 30, mechanical_minutes: 30, orders: [{ sap_order: "2", minutes: 30 }] },
        { equipment: "L504-HF201-123001", machine: "HF201", station: "Otro equipo", minutes: 10, orders: [] },
    ];
    const groups = context.groupSapOffendersByEquipment(context.offenders);
    assert.equal(groups.length, 2);
    assert.equal(groups[0].equipment, "123000");
    assert.equal(groups[0].minutes, 50);
    assert.equal(groups[0].electrical_minutes, 20);
    assert.equal(groups[0].mechanical_minutes, 30);
    assert.equal(groups[0].orders.length, 2);
    assert.deepEqual(JSON.parse(JSON.stringify(groups[0].orders.map(order => [order.sap_order, order.machine]))), [["2", "HF201"], ["1", "HF101"]]);
    const rows = context.renderSapOrderRows(groups[0].orders, true);
    assert.match(rows, /<td>2<\/td><td>HF201<\/td>/);
    assert.match(rows, /<td>1<\/td><td>HF101<\/td>/);
    vm.runInContext("state.sapOffendersData = { sap_offenders: offenders }; state.selectedSapEquipment = new Set(['123000'])", context);
    context.renderSapEquipmentFilter();
    context.renderSapOffenderChart();
    assert.equal((nodes.get("#sapEquipmentOptions").innerHTML.match(/type="checkbox"/g) || []).length, 2);
    assert.doesNotMatch(nodes.get("#sapEquipmentOptions").innerHTML, /HF101|HF201/);
    assert.match(nodes.get("#sapOffendersChart").innerHTML, /50 min/);
    assert.doesNotMatch(nodes.get("#sapOffendersChart").innerHTML, /HF101|HF201/);
});

test("Escape y clic externo cierran ambos detalles SAP", () => {
    const { context, nodes, listeners } = createDashboard();
    context.bindEvents();
    nodes.get("#sapOffendersDetail").textContent = "detalle equipo";
    nodes.get("#sapMachinesDetail").textContent = "detalle máquina";
    listeners.get("keydown")({ key: "Escape" });
    assert.equal(nodes.get("#sapOffendersDetail").textContent, "");
    assert.equal(nodes.get("#sapMachinesDetail").textContent, "");
    nodes.get("#sapOffendersDetail").textContent = "detalle equipo";
    nodes.get("#sapMachinesDetail").textContent = "detalle máquina";
    listeners.get("click")({ target: { closest() { return null; } } });
    assert.equal(nodes.get("#sapOffendersDetail").textContent, "");
    assert.equal(nodes.get("#sapMachinesDetail").textContent, "");
});

test("desglose muestra solo categorias con minutos", () => {
    const { context } = createDashboard();
    const breakdown = context.sapOffenderBreakdown({ electrical_minutes: 12, mechanical_minutes: 0, other_minutes: 3 });
    assert.deepEqual(JSON.parse(JSON.stringify(breakdown)), [["Eléctrico", 12], ["Otros o sin clasificar", 3]]);
});

test("detalle SAP prioriza circunstancias y escapa texto", () => {
    const { context } = createDashboard();
    const html = context.renderSapOrderCircumstance({ circumstance: "<Falla> & revisión", detail: "Otro detalle" });
    assert.match(html, /&lt;Falla&gt; &amp; revisión/);
    assert.doesNotMatch(html, /Otro detalle|<Falla>/);
    assert.match(context.renderSapOrderCircumstance({ detail: "Detalle alternativo" }), /Detalle alternativo/);
    assert.match(context.renderSapOrderCircumstance({}), /Sin detalle SAP/);
});

test("filtro SAP consulta su propio rango y conserva los KPI generales", async () => {
    const { context, nodes } = createDashboard();
    const general = { marker: "general" };
    context.general = general;
    vm.runInContext("state.data = general", context);
    let url;
    context.fetch = async request => {
        url = request;
        return { ok: true, json: async () => ({ marker: "sap" }) };
    };
    await context.loadSapOffenders();
    assert.match(url, /start_date=2026-01-01&end_date=2026-01-31/);
    assert.equal(vm.runInContext("state.data", context), general);
    assert.equal(vm.runInContext("state.sapOffendersData.marker", context), "sap");
    nodes.get("#sapOffendersStart").value = "2026-02-01";
    await context.loadSapOffenders();
    assert.match(nodes.get("#sapOffendersChart").textContent, /No fue posible/);
});

test("una respuesta anterior no reemplaza el ultimo rango SAP", async () => {
    const { context, nodes } = createDashboard();
    const responses = [];
    context.fetch = () => new Promise(resolve => responses.push(resolve));
    const first = context.loadSapOffenders();
    nodes.get("#sapOffendersEnd").value = "2026-01-15";
    const second = context.loadSapOffenders();
    responses[1]({ ok: true, json: async () => ({ marker: "nuevo" }) });
    await second;
    responses[0]({ ok: true, json: async () => ({ marker: "antiguo" }) });
    await first;
    assert.equal(vm.runInContext("state.sapOffendersData.marker", context), "nuevo");
});

test("detalle por equipo muestra máquina desconocida y escapa su valor", () => {
    const { context } = createDashboard();
    const groups = context.groupSapOffendersByEquipment([
        { equipment: "123000", machine: "", orders: [{ sap_order: "1" }] },
        { equipment: "123000", machine: "<HF101>", orders: [{ sap_order: "2" }] },
    ]);
    const rows = context.renderSapOrderRows(groups[0].orders, true);
    assert.match(rows, /<td>1<\/td><td>Sin identificar<\/td>/);
    assert.match(rows, /<td>2<\/td><td>&lt;HF101&gt;<\/td>/);
    assert.doesNotMatch(context.renderSapOrderRows(groups[0].orders), /Sin identificar|&lt;HF101&gt;/);
});