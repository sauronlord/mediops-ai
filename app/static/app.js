const $ = (s) => document.querySelector(s);
const inr = (n) => "₹" + Number(n || 0).toLocaleString("en-IN", { maximumFractionDigits: 0 });
const pill = (s) => `<span class="pill p-${s}">${String(s).replace(/_/g, " ")}</span>`;
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!r.ok) { const e = await r.json().catch(() => ({})); throw new Error(e.detail || r.statusText); }
  return r.status === 204 ? null : r.json();
}
function toast(msg) { const t = $("#toast"); t.textContent = msg; t.classList.add("show"); setTimeout(() => t.classList.remove("show"), 2500); }

let charts = {};
function chart(id, cfg) { charts[id]?.destroy(); charts[id] = new Chart(document.getElementById(id), cfg); }

// ---------- navigation ----------
const loaders = { dashboard: loadDashboard, inventory: loadInventory, forecast: loadForecastView,
  expiry: loadExpiry, procurement: loadProcurement, research: () => {} };
document.querySelectorAll("nav a").forEach((a) => a.onclick = () => show(a.dataset.view));
function show(view) {
  document.querySelectorAll("nav a").forEach((x) => x.classList.toggle("active", x.dataset.view === view));
  document.querySelectorAll(".view").forEach((x) => x.classList.toggle("active", x.id === view));
  loaders[view]().catch((e) => toast(e.message));
}

// ---------- dashboard ----------
async function loadDashboard() {
  const [ins, meds] = await Promise.all([api("/api/insights"), api("/api/medicines")]);
  const k = ins.kpis;
  $("#kpis").innerHTML = [
    ["Medicines", k.total_medicines], ["Inventory value", inr(k.inventory_value)],
    ["Low / out of stock", k.low_or_out, k.low_or_out > 0], ["Overstocked", k.overstock],
    ["Value at expiry risk", inr(k.value_at_risk_of_expiry), k.value_at_risk_of_expiry > 0],
    ["Expired in stock", inr(k.expired_value), k.expired_value > 0],
    ["Items to reorder", k.reorder_items], ["Reorder cost", inr(k.reorder_cost)],
  ].map(([l, v, w]) => `<div class="kpi ${w ? "warn" : ""}"><div class="l">${l}</div><div class="v">${v}</div></div>`).join("");
  $("#insights").innerHTML = ins.insights.map((t) => `<li>${esc(t)}</li>`).join("");
  const counts = {}; meds.forEach((m) => counts[m.status] = (counts[m.status] || 0) + 1);
  const colors = { healthy: "#12b76a", low: "#f79009", out_of_stock: "#d92d20", overstock: "#2e90fa" };
  chart("statusChart", { type: "doughnut", data: { labels: Object.keys(counts).map((s) => s.replace(/_/g, " ")),
    datasets: [{ data: Object.values(counts), backgroundColor: Object.keys(counts).map((s) => colors[s]) }] },
    options: { plugins: { legend: { position: "bottom" } } } });
}

// ---------- inventory ----------
async function loadInventory() {
  const meds = await api("/api/medicines");
  $("#invTable").innerHTML = `<tr><th>Medicine</th><th>Category</th><th>Stock</th><th>Status</th><th>Days cover</th>
    <th>Avg/day</th><th>Next expiry</th><th>Expiry risk</th><th>Supplier</th></tr>` +
    meds.map((m) => `<tr class="click" data-id="${m.id}"><td><b>${esc(m.name)}</b></td><td>${esc(m.category)}</td>
      <td>${m.stock} ${esc(m.unit)}</td><td>${pill(m.status)}</td><td>${m.days_of_cover ?? "—"}</td>
      <td>${m.avg_daily_demand}</td><td>${m.next_expiry ?? "—"}</td><td>${m.at_risk_value ? inr(m.at_risk_value) : "—"}</td>
      <td>${esc(m.supplier)}</td></tr>`).join("");
  document.querySelectorAll("#invTable tr.click").forEach((tr) => tr.onclick = () => showMed(tr.dataset.id));
}

async function showMed(id) {
  const m = await api(`/api/medicines/${id}`);
  const box = $("#medDetail"); box.classList.remove("hidden");
  box.innerHTML = `<div class="head"><h3>${esc(m.name)} — batches</h3><button class="sm ghost" style="color:var(--red);border-color:var(--red)" id="delMed">Delete</button></div>
    <table><tr><th>Batch</th><th>Qty</th><th>Expiry</th><th>Received</th></tr>
    ${m.batches.map((b) => `<tr><td>${esc(b.batch_no)}</td><td>${b.quantity}</td><td>${b.expiry_date}</td><td>${b.received_date}</td></tr>`).join("")}</table>
    <div class="inline">
      <input id="bNo" placeholder="Batch no" /><input id="bQty" type="number" placeholder="Qty" />
      <input id="bExp" type="date" /><button class="sm" id="addBatch">Receive batch</button>
      <input id="dQty" type="number" placeholder="Dispense qty" /><button class="sm" id="disp">Dispense (FEFO)</button>
    </div>`;
  $("#addBatch").onclick = async () => {
    try { await api(`/api/medicines/${id}/batches`, { method: "POST", body: JSON.stringify({
      batch_no: $("#bNo").value || "NEW", quantity: +$("#bQty").value, expiry_date: $("#bExp").value }) });
      toast("Batch received"); loadInventory(); showMed(id);
    } catch (e) { toast(e.message); }
  };
  $("#disp").onclick = async () => {
    try { const r = await api(`/api/medicines/${id}/dispense`, { method: "POST", body: JSON.stringify({ quantity: +$("#dQty").value }) });
      toast(`Dispensed ${r.dispensed} from ${r.from_batches.map((b) => b.batch_no).join(", ")}`); loadInventory(); showMed(id);
    } catch (e) { toast(e.message); }
  };
  $("#delMed").onclick = async () => {
    if (!confirm(`Delete ${m.name} and all its batches?`)) return;
    await api(`/api/medicines/${id}`, { method: "DELETE" }); box.classList.add("hidden"); toast("Deleted"); loadInventory();
  };
  box.scrollIntoView({ behavior: "smooth" });
}

$("#addMedBtn").onclick = () => $("#addMedForm").classList.toggle("hidden");
$("#addMedForm").onsubmit = async (e) => {
  e.preventDefault();
  const body = Object.fromEntries([...new FormData(e.target)].filter(([, v]) => v !== ""));
  ["unit_cost", "reorder_level", "lead_time_days"].forEach((k) => k in body && (body[k] = +body[k]));
  try { await api("/api/medicines", { method: "POST", body: JSON.stringify(body) });
    e.target.reset(); e.target.classList.add("hidden"); toast("Medicine added"); loadInventory();
  } catch (err) { toast(err.message); }
};

// ---------- forecast ----------
async function loadForecastView() {
  if (!$("#fcMed").options.length) {
    const meds = await api("/api/medicines");
    $("#fcMed").innerHTML = meds.map((m) => `<option value="${m.id}">${esc(m.name)}</option>`).join("");
  }
  const f = await api(`/api/forecast/${$("#fcMed").value}?horizon=${$("#fcHorizon").value}`);
  $("#fcStats").innerHTML = [["Model", f.method], ["Avg daily demand", f.avg_daily_demand],
    [`Forecast (${f.points.length}d total)`, Math.round(f.total_forecast)],
    ["Backtest MAPE", f.backtest_mape_pct != null ? f.backtest_mape_pct + "%" : "n/a"]]
    .map(([l, v]) => `<div class="kpi"><div class="l">${l}</div><div class="v">${v}</div></div>`).join("");
  const labels = [...f.history.map((h) => h.date), ...f.points.map((p) => p.date)];
  const n = f.history.length;
  chart("fcChart", { type: "line", data: { labels, datasets: [
    { label: "Actual", data: f.history.map((h) => h.quantity), borderColor: "#0f766e", pointRadius: 0, tension: .2 },
    { label: "Forecast", data: [...Array(n).fill(null), ...f.points.map((p) => p.forecast)],
      borderColor: "#f79009", borderDash: [6, 4], pointRadius: 0, tension: .2 }] },
    options: { interaction: { mode: "index", intersect: false }, scales: { x: { ticks: { maxTicksLimit: 12 } }, y: { beginAtZero: true } } } });
}
$("#fcMed").onchange = $("#fcHorizon").onchange = () => loadForecastView().catch((e) => toast(e.message));

// ---------- expiry ----------
async function loadExpiry() {
  const a = await api(`/api/alerts/expiry?days=${$("#expDays").value}`);
  $("#expTable").innerHTML = a.length ? `<tr><th>Medicine</th><th>Batch</th><th>Qty</th><th>Expiry</th><th>Days left</th>
    <th>Expected use</th><th>Value</th><th>Severity</th><th>Recommended action</th></tr>` +
    a.map((x) => `<tr><td>${esc(x.medicine)}</td><td>${esc(x.batch_no)}</td><td>${x.quantity}</td><td>${x.expiry_date}</td>
      <td>${x.days_to_expiry}</td><td>${x.expected_use_before_expiry}</td><td>${inr(x.value)}</td><td>${pill(x.severity)}</td>
      <td class="wrap">${esc(x.recommended_action)}</td></tr>`).join("") : `<tr><td class="muted">No batches expiring in this window.</td></tr>`;
}
$("#expDays").onchange = () => loadExpiry();

// ---------- procurement ----------
async function loadProcurement() {
  const [p, po] = await Promise.all([api("/api/procurement/recommendations"), api("/api/procurement/orders")]);
  $("#procTable").innerHTML = p.length ? `<tr><th>Medicine</th><th>Supplier</th><th>Stock</th><th>Reorder point</th>
    <th>Safety stock</th><th>Order qty</th><th>Est. cost</th><th>Urgency</th><th>Why</th></tr>` +
    p.map((x) => `<tr><td>${esc(x.medicine)}</td><td>${esc(x.supplier)}</td><td>${x.current_stock}</td><td>${x.reorder_point}</td>
      <td>${x.safety_stock}</td><td><b>${x.recommended_qty}</b></td><td>${inr(x.estimated_cost)}</td><td>${pill(x.urgency)}</td>
      <td class="wrap muted">${esc(x.reason)}</td></tr>`).join("") : `<tr><td class="muted">Nothing to reorder right now.</td></tr>`;
  $("#poTable").innerHTML = po.length ? `<tr><th>#</th><th>Medicine</th><th>Supplier</th><th>Qty</th><th>Est. cost</th><th>Status</th><th>Created</th></tr>` +
    po.map((o) => `<tr><td>${o.id}</td><td>${esc(o.medicine)}</td><td>${esc(o.supplier)}</td><td>${o.quantity}</td>
      <td>${inr(o.estimated_cost)}</td><td>${pill(o.status)}</td><td>${o.created_at}</td></tr>`).join("") : `<tr><td class="muted">No purchase orders yet.</td></tr>`;
}
$("#createPO").onclick = async () => { const r = await api("/api/procurement/orders", { method: "POST" }); toast(`${r.created} draft POs created`); loadProcurement(); };

// ---------- research ----------
$("#resForm").onsubmit = async (e) => {
  e.preventDefault();
  $("#resOut").innerHTML = `<p class="muted">Searching PubMed…</p>`;
  try {
    const r = await api(`/api/research?q=${encodeURIComponent($("#resQ").value)}&limit=6`);
    $("#resOut").innerHTML = (r.overview ? `<div class="card overview"><h3>AI evidence summary</h3>${esc(r.overview)}</div>` : "") +
      (r.papers.length ? r.papers.map((p, i) => `<div class="card paper"><h4>[${i + 1}] ${esc(p.title)}</h4>
        <div class="meta">${esc(p.journal)} · ${esc(p.year)} · <a href="${p.url}" target="_blank" rel="noopener">PMID ${p.pmid}</a></div>
        <div><b>Key findings:</b> ${esc(p.summary)}</div></div>`).join("") : `<p class="muted">No results.</p>`) +
      `<p class="muted">Research summaries are for information only and are not medical advice.</p>`;
  } catch (err) { $("#resOut").innerHTML = `<p class="muted">${esc(err.message)}</p>`; }
};

$("#reseed").onclick = async () => { if (!confirm("Reset all data to the demo dataset?")) return;
  await api("/api/admin/reseed", { method: "POST" }); $("#fcMed").innerHTML = ""; toast("Demo data reset"); show("dashboard"); };

show("dashboard");
