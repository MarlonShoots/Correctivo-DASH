const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "..", "static", "kpis.js"), "utf8");

function controller() {
    const context = vm.createContext({
        document: { querySelector: () => ({}), addEventListener: () => {} },
    });
    vm.runInContext(source, context);
    return context;
}

function fixture() {
    const orders = [
        { sap_order: "1", shift: "A", downtime: 10 },
        { sap_order: "2", shift: "A", downtime: 40 },
        { sap_order: "3", shift: "A", downtime: 30 },
        { sap_order: "4", shift: "A", downtime: 20 },
        { sap_order: "5", shift: "B", downtime: 15 },
        { sap_order: "6", shift: "A", downtime: 90 },
        { sap_order: "7", shift: "A", downtime: 80 },
        { sap_order: "8", shift: "A", downtime: 70 },
        { sap_order: "0008", shift: "B", downtime: 70 },
        { sap_order: "9", shift: "A", downtime: 60 },
    ];
    const references = orders.slice(0, 7).map(order => ({
        sap_order: order.sap_order,
        notification: ["6", "7"].includes(order.sap_order) ? "shared" : order.sap_order,
    }));
    references.push({ sap_order: "8", notification: "8" });
    return { orders, sap_offenders: [{ station: "Sistema", orders: references }] };
}

test("system comparison keeps only included unique orders per shift", () => {
    const context = controller();
    context.input = fixture();
    const result = JSON.parse(vm.runInContext("JSON.stringify(calculateSystemComparison(input))", context));

    assert.equal(result.total, 9);
    assert.equal(result.ambiguous, 3);
    assert.equal(result.missing, 1);
    assert.equal(result.systems[0].shifts.A, 100);
    assert.equal(result.systems[0].shifts.B, 15);
    assert.deepEqual(result.systems[0].orders.A.map(order => order.sap_order), ["1", "2", "3", "4"]);
    assert.deepEqual(result.systems[0].orders.B.map(order => order.sap_order), ["5"]);
});

test("system detail shows only the three largest included orders for the chosen shift", () => {
    const context = controller();
    context.input = fixture();
    const html = vm.runInContext(`
        systemComparison = { detail: { innerHTML: "" } };
        showSystemComparisonOrders(calculateSystemComparison(input).systems[0], "A");
        systemComparison.detail.innerHTML;
    `, context);

    assert.match(html, /<td>2<\/td>[\s\S]*<td>3<\/td>[\s\S]*<td>4<\/td>/);
    assert.doesNotMatch(html, /<td>(1|5|6|7|8|9)<\/td>/);
});

test("system detail reports when a shift has no included orders", () => {
    const context = controller();
    context.input = fixture();
    const html = vm.runInContext(`
        systemComparison = { detail: { innerHTML: "" } };
        showSystemComparisonOrders(calculateSystemComparison(input).systems[0], "C");
        systemComparison.detail.innerHTML;
    `, context);

    assert.match(html, /Sin órdenes con parada para este turno/);
});

test("system incidents use the full SAP circumstance and escape its contents", () => {
    const context = controller();
    context.input = fixture();
    context.input.sap_offenders[0].orders[1].circumstance = `${"Falla ".repeat(35)}<script>fin</script>`;
    context.input.sap_offenders[0].orders[1].detail = "Detalle alternativo";
    const html = vm.runInContext(`
        systemComparison = { detail: { innerHTML: "" } };
        showSystemComparisonOrders(calculateSystemComparison(input).systems[0], "A");
        systemComparison.detail.innerHTML;
    `, context);

    assert.match(html, /Ver detalle completo/);
    assert.ok(html.includes(`${"Falla ".repeat(35)}&lt;script&gt;fin&lt;/script&gt;`));
    assert.doesNotMatch(html, /<script>/);
    assert.doesNotMatch(html, /Detalle alternativo/);
});

test("system incidents fall back to complete order detail and label missing text", () => {
    const context = controller();
    context.input = fixture();
    context.input.orders[1].detail = "resumen parcial";
    context.input.sap_offenders[0].orders[1].detail = "Detalle SAP completo";
    const html = vm.runInContext(`
        systemComparison = { detail: { innerHTML: "" } };
        showSystemComparisonOrders(calculateSystemComparison(input).systems[0], "A");
        systemComparison.detail.innerHTML;
    `, context);

    assert.match(html, /Detalle SAP completo/);
    assert.doesNotMatch(html, /resumen parcial/);
    assert.match(html, /Sin detalle SAP/);
});
