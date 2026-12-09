const elements = {
    startDate: document.querySelector("#startDate"), endDate: document.querySelector("#endDate"),
    machine: document.querySelector("#machine"), machinePalette: document.querySelector("#machinePalette"), apply: document.querySelector("#apply"), search: document.querySelector("#search"),
    orderCount: document.querySelector("#orderCount"), openCount: document.querySelector("#openCount"), overdueCount: document.querySelector("#overdueCount"), statusFilter: document.querySelector("#statusFilter"), machineCount: document.querySelector("#machineCount"), noticeCount: document.querySelector("#noticeCount"),
    periodDetail: document.querySelector("#periodDetail"), rows: document.querySelector("#rows"), empty: document.querySelector("#empty"), toast: document.querySelector("#toast"),
};
let orders = [];

document.addEventListener("DOMContentLoaded", () => {
    const today = new Date().toISOString().slice(0, 10);
    elements.startDate.value = `${today.slice(0, 7)}-01`;
    elements.endDate.value = today;
    elements.apply.addEventListener("click", loadPm);
    elements.machine.addEventListener("change", loadPm);
    elements.statusFilter.addEventListener("change", renderRows);
    elements.search.addEventListener("input", renderRows);
    window.lucide?.createIcons();
    loadPm();
});

function escapeHtml(value) { return String(value ?? "").replace(/[&<>"']/g, char => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char])); }
function displayDate(value) { return String(value ?? "").trim().split(" ")[0]; }
function statusBadge(order) {
    const status = String(order.status ?? "").trim().toLowerCase();
    const label = status === "cerrada" ? "Cerrada" : status === "notificada" ? "Notificada" : "Pendiente";
    return `<span class="pm-status ${status === "cerrada" || status === "notificada" ? "notified" : "pending"}">${label}</span>${order.overdue ? ' <span class="pm-status pending">Vencida</span>' : ""}`;
}
function showError(message) { elements.toast.textContent = message; elements.toast.className = "toast show error"; }

async function loadPm() {
    const query = new URLSearchParams({ start_date: elements.startDate.value, end_date: elements.endDate.value, machine: elements.machine.value });
    try {
        const response = await fetch(`/api/pm?${query}`, { cache: "no-store" });
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.error || "No fue posible cargar PM.");
        orders = payload.orders;
        const selected = elements.machine.value;
        elements.machine.innerHTML = `<option value="">Todas las HF</option>${payload.machines.map(machine => `<option value="${machine}">${machine}</option>`).join("")}`;
        elements.machine.value = selected;
        renderMachinePalette(payload.machines);
        renderRows();
    } catch (error) { showError(error.message); }
}

function renderRows() {
    const search = elements.search.value.trim().toLowerCase();
    const statusFilter = elements.statusFilter.value;
    const filtered = orders.filter(order => {
        const status = String(order.status || "").trim().toLowerCase();
        const matchesStatus = statusFilter === "all" || (statusFilter === "open" && status !== "cerrada")
            || (statusFilter === "overdue" && order.overdue)
            || (statusFilter === "pending" && status === "pendiente")
            || (statusFilter === "notified" && status === "notificada")
            || (statusFilter === "closed" && status === "cerrada");
        return matchesStatus && (!search || Object.values(order).join(" ").toLowerCase().includes(search));
    });
    elements.rows.innerHTML = filtered.map(order => `<tr><td>${escapeHtml(displayDate(order.occurred_at))}</td><td>${escapeHtml(order.created_date || "Sin verificar")}</td><td class="table-primary">${escapeHtml(order.machine)}</td><td>${escapeHtml(order.notification)}</td><td>${escapeHtml(order.sap_order)}</td><td>${escapeHtml(order.description)}</td><td>${escapeHtml(order.observation)}</td><td>${escapeHtml(order.owner || "Sin nombre de puesto")}</td><td>${statusBadge(order)}</td><td>${escapeHtml(order.due_date || "Sin verificar")}</td><td>${escapeHtml(order.checked_at || "Sin verificar")}</td></tr>`).join("");
    elements.empty.hidden = filtered.length > 0;
    elements.orderCount.textContent = orders.length.toLocaleString("es-CL");
    elements.openCount.textContent = orders.filter(order => String(order.status || "").trim().toLowerCase() !== "cerrada").length.toLocaleString("es-CL");
    elements.overdueCount.textContent = orders.filter(order => order.overdue).length.toLocaleString("es-CL");
    elements.machineCount.textContent = new Set(orders.map(order => order.machine)).size;
    elements.noticeCount.textContent = new Set(orders.map(order => order.notification)).size;
    elements.periodDetail.textContent = `${elements.startDate.value} a ${elements.endDate.value}`;
}

function renderMachinePalette(machines) {
    const selectedMachine = elements.machine.value;
    const chips = [{ value: "", label: "Todas" }, ...machines.map(machine => ({ value: machine, label: machine }))];
    elements.machinePalette.innerHTML = chips.map(chip => `<button type="button" class="pm-machine-chip ${chip.value === selectedMachine ? "active" : ""}" data-machine="${escapeHtml(chip.value)}" aria-pressed="${chip.value === selectedMachine}">${escapeHtml(chip.label)}</button>`).join("");
    elements.machinePalette.querySelectorAll("button").forEach(button => button.addEventListener("click", () => {
        elements.machine.value = button.dataset.machine;
        loadPm();
    }));
}