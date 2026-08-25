"use strict";
const API = "";
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));

async function getJSON(path) {
  const r = await fetch(API + path);
  if (!r.ok) throw new Error(path + " -> " + r.status);
  return r.json();
}
async function post(path) {
  const r = await fetch(API + path, { method: "POST" });
  return r.json().catch(() => ({}));
}
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(t._h);
  t._h = setTimeout(() => t.classList.remove("show"), 2600);
}
const fmt = (n) => (n === null || n === undefined ? "—" : Number(n).toLocaleString());
const pct = (n) => (n === null || n === undefined ? "—" : (n * 100).toFixed(1) + "%");
const rupee = (n) => (n === null || n === undefined ? "—" : "₹" + Number(n).toLocaleString(undefined, { maximumFractionDigits: 0 }));

let activeSection = "overview";
let selectedTrace = null;

/* ---------------- navigation ---------------- */
$$(".nav-item").forEach((el) =>
  el.addEventListener("click", () => {
    $$(".nav-item").forEach((n) => n.classList.remove("active"));
    el.classList.add("active");
    activeSection = el.dataset.sec;
    $$(".section").forEach((s) => s.classList.remove("active"));
    $("#sec-" + activeSection).classList.add("active");
    refreshActive();
  })
);

/* ---------------- demo controls ---------------- */
$$("button[data-act]").forEach((btn) =>
  btn.addEventListener("click", async () => {
    const act = btn.dataset.act;
    btn.disabled = true;
    try {
      const res = await post("/api/v1/demo/" + act);
      toast(labelFor(act, res));
      await refreshAll();
      if (act === "run-normal-ndr" && res.agent_result) showAgentResult(res.agent_result);
    } catch (e) {
      toast("Error: " + e.message);
    } finally {
      btn.disabled = false;
    }
  })
);
$("#rolloutSelect").addEventListener("change", async (e) => {
  const res = await post("/api/v1/demo/agent-rollout/" + e.target.value);
  toast("Agent rollout → " + (res.agent_rollout || e.target.value));
  refreshAll();
});

function labelFor(act, res) {
  const map = {
    start: "Traffic started", stop: "Traffic stopped", reset: "Demo reset",
    "inject-schema-drift": "Schema drift injected — contract now broken",
    "restore-schema": "Schema restored",
    "deploy-parser-v2": "Parser V2 deployed (simulated)",
    "replay-dlq": `DLQ replay: ${res.replayed ?? 0} replayed`,
    "rebuild-features": `Rebuilt ${res.rebuilt ?? 0} feature sets`,
    "run-normal-ndr": "NDR agent run complete",
  };
  return map[act] || act;
}

function showAgentResult(r) {
  const acts = (r.actions || []).map((a) => `${a.action_type}:${a.status}`).join(", ");
  toast(`Agent (${r.priority || "-"}) p=${r.recovery_probability ?? "-"} → ${acts || "no actions"}`);
}

/* ---------------- status pills ---------------- */
function statusClass(v, kind) {
  if (kind === "model") return v === "HEALTHY" ? "ok" : v === "DEGRADED" ? "warn" : "bad";
  if (kind === "dq") return v >= 0.98 ? "ok" : v >= 0.9 ? "warn" : "bad";
  return "ok";
}
async function refreshPills() {
  const m = await getJSON("/api/v1/system/metrics");
  const pills = [
    { label: "Pipeline", val: m.pipeline_health, cls: m.pipeline_health === "HEALTHY" ? "ok" : "bad" },
    { label: "Model", val: m.model_status, cls: statusClass(m.model_status, "model") },
    { label: "Agent", val: m.agent_status, cls: m.agent_status === "BLOCKED" ? "bad" : m.agent_status === "FULL" ? "ok" : "warn" },
    { label: "DLQ", val: fmt(m.dlq_size), cls: m.dlq_size > 0 ? "warn" : "ok" },
    { label: "Unsafe", val: fmt(m.unsafe_actions), cls: m.unsafe_actions > 0 ? "bad" : "ok" },
  ];
  $("#statusPills").innerHTML = pills
    .map((p) => `<span class="pill ${p.cls}"><span class="dot"></span>${p.label}: <b>${p.val}</b></span>`)
    .join("");
  return m;
}

/* ---------------- overview ---------------- */
function kpi(label, value, sub, cls = "") {
  return `<div class="kpi ${cls}"><div class="k-label">${label}</div><div class="k-value">${value}</div><div class="k-sub">${sub || ""}</div></div>`;
}
async function refreshOverview(m) {
  m = m || (await getJSON("/api/v1/system/metrics"));
  const fresh = m.feature_freshness_seconds;
  const freshCls = m.feature_state === "STALE" ? "bad" : m.feature_state === "NONE" ? "warn" : "good";
  const cards = [
    kpi("Events Processed", fmt(m.events_processed), fmt(m.normalized_events) + " normalized", "accent"),
    kpi("Events / sec", m.events_per_second, "live ingestion"),
    kpi("DLQ Size", fmt(m.dlq_size), "quarantined", m.dlq_size > 0 ? "warn" : "good"),
    kpi("Schema Failure Rate", pct(m.schema_failure_rate), "rolling 30s", m.schema_failure_rate > 0.01 ? "bad" : "good"),
    kpi("Feature Freshness", fresh === null ? "—" : Math.round(fresh) + "s", m.feature_state || "", freshCls),
    kpi("Model Status", m.model_status, "", statusClass(m.model_status, "model") === "ok" ? "good" : statusClass(m.model_status, "model")),
    kpi("Agent Status", m.agent_status, "rollout", m.agent_status === "BLOCKED" ? "bad" : "good"),
    kpi("Predictions", fmt(m.predictions), "total"),
    kpi("Tool Success", pct(m.tool_success_rate), fmt(m.actions_executed) + " executed", "good"),
    kpi("Actions Blocked", fmt(m.actions_blocked), "by guardrails", m.actions_blocked > 0 ? "warn" : ""),
    kpi("Unsafe Actions", fmt(m.unsafe_actions), "must stay 0", m.unsafe_actions > 0 ? "bad" : "good"),
  ];
  $("#kpiGrid").innerHTML = cards.join("");

  const drift = m.schema_failure_rate > 0.01;
  const stale = m.feature_state === "STALE";
  const modelBad = m.model_status !== "HEALTHY";
  const stages = [
    { n: "Producer", s: "emitting", c: "ok" },
    { n: "API", s: "healthy", c: "ok" },
    { n: "Event Bus", s: "streaming", c: "ok" },
    { n: "Validator", s: drift ? "failing" : "valid", c: drift ? "bad" : "ok" },
    { n: "Normalizer", s: "canonical", c: drift ? "warn" : "ok" },
    { n: "Features", s: stale ? "STALE" : "fresh", c: stale ? "bad" : "ok" },
    { n: "Model", s: m.model_status, c: modelBad ? "warn" : "ok" },
    { n: "Agent", s: m.agent_status === "BLOCKED" || modelBad ? "gated" : "active", c: modelBad ? "bad" : "ok" },
  ];
  $("#pipeline").innerHTML = stages
    .map((st, i) => `<div class="stage ${st.c}"><div class="s-name">${st.n}</div><div class="s-status">${st.s}</div></div>${i < stages.length - 1 ? '<div class="arrow">→</div>' : ""}`)
    .join("");
}

/* ---------------- incidents ---------------- */
async function refreshIncidents() {
  const { incidents } = await getJSON("/api/v1/incidents");
  if (!incidents.length) { $("#incidentList").innerHTML = '<div class="panel"><p class="muted">No incidents. System healthy.</p></div>'; return; }
  $("#incidentList").innerHTML = incidents.map((i) => {
    const sev = i.status === "RESOLVED" ? "ok" : i.severity === "SEV-2" ? "bad" : "warn";
    const d = i.details || {};
    return `<div class="panel">
      <div style="display:flex;align-items:center;gap:10px;margin-bottom:8px">
        <span class="badge ${sev}">${i.severity}</span>
        <h3 style="margin:0">${i.title}</h3>
        <span class="badge ${i.status === 'RESOLVED' ? 'ok' : i.status === 'MITIGATING' ? 'warn' : 'bad'}" style="margin-left:auto">${i.status}</span>
      </div>
      <p class="desc" style="margin:0 0 10px"><b>Root cause:</b> ${i.root_cause}</p>
      <div class="kpi-grid" style="margin-bottom:12px">
        ${kpi("Affected stream", i.affected_stream, "")}
        ${kpi("Affected model", i.affected_model, "")}
        ${kpi("Schema fail rate", pct(d.schema_failure_rate), "")}
        ${kpi("DLQ unresolved", fmt(d.dlq_unresolved), "")}
      </div>
      <div class="payload-diff">
        <div><div class="muted" style="margin-bottom:4px">Expected (contract V1)</div><pre class="code ok">${JSON.stringify(d.expected_payload || {}, null, 2)}</pre></div>
        <div><div class="muted" style="margin-bottom:4px">Received (drift)</div><pre class="code bad">${JSON.stringify(d.received_payload || {}, null, 2)}</pre></div>
      </div>
    </div>`;
  }).join("");
}

/* ---------------- data quality ---------------- */
async function refreshQuality() {
  const { datasets } = await getJSON("/api/v1/data-quality");
  const head = `<tr><th>Dataset</th><th>Completeness</th><th>Validity</th><th>Uniqueness</th><th>Freshness</th><th>Conformity</th><th>Score</th><th>Contract</th></tr>`;
  const rows = datasets.map((d) => {
    const cb = d.contract_status === "DRIFT" ? "bad" : "ok";
    const sc = d.score >= 0.98 ? "ok" : d.score >= 0.9 ? "warn" : "bad";
    return `<tr>
      <td><b>${d.dataset}</b></td>
      <td>${pct(d.completeness)}</td><td>${pct(d.validity)}</td><td>${pct(d.uniqueness)}</td>
      <td>${Math.round(d.freshness_seconds)}s</td><td>${pct(d.schema_conformity)}</td>
      <td><span class="badge ${sc}">${pct(d.score)}</span></td>
      <td><span class="badge ${cb}">${d.contract_status}</span></td>
    </tr>`;
  }).join("");
  $("#dqTable").innerHTML = head + rows;

  const chain = ["courier ndr_reason (raw)", "normalized_ndr_reason", "reason_code feature", "recovery_model_v1", "recovery_probability", "agent decision", "mock action"];
  $("#lineage").innerHTML = chain.map((c, i) => `<div class="node">${c}</div>${i < chain.length - 1 ? '<div class="conn">↓</div>' : ""}`).join("");
}

/* ---------------- ML health ---------------- */
async function refreshML() {
  const h = await getJSON("/api/v1/ml/health");
  const cls = h.status === "HEALTHY" ? "good" : h.status === "DEGRADED" ? "warn" : "bad";
  $("#mlKpis").innerHTML = [
    kpi("Model Version", h.model_version, "", "accent"),
    kpi("Status", h.status, h.reason || "", cls),
    kpi("Predictions", fmt(h.predictions_total), "total"),
    kpi("Predictions / min", fmt(h.predictions_per_minute), "throughput"),
    kpi("Feature Freshness", h.feature_age_seconds === null ? "—" : Math.round(h.feature_age_seconds) + "s", h.feature_state || ""),
    kpi("Last p(recovery)", h.last_prediction ? h.last_prediction.recovery_probability : "—", h.last_prediction ? h.last_prediction.shipment_id : ""),
  ].join("");
  const m = h.synthetic_metrics || {};
  const cm = m.confusion_matrix || [[0, 0], [0, 0]];
  $("#mlMetrics").innerHTML = `<tr><th>ROC-AUC</th><th>Precision</th><th>Recall</th><th>F1</th><th>Train / Test</th><th>Confusion (rows=actual)</th></tr>
    <tr><td><b>${(m.roc_auc||0).toFixed(3)}</b></td><td>${(m.precision||0).toFixed(3)}</td><td>${(m.recall||0).toFixed(3)}</td><td>${(m.f1||0).toFixed(3)}</td>
    <td>${fmt(m.n_train)} / ${fmt(m.n_test)}</td>
    <td class="mono">[[${cm[0]}], [${cm[1]}]]<br><span class="muted">rows: RTO, Recovered</span></td></tr>`;
}

/* ---------------- traces ---------------- */
async function refreshTraces() {
  const { runs } = await getJSON("/api/v1/agents/runs?limit=15");
  $("#runList").innerHTML = runs.length ? runs.map((r) => {
    const a = r.actions[0];
    const st = a ? a.status : "—";
    const cls = st === "blocked" ? "bad" : st === "simulated_sent" ? "ok" : st === "shadow" ? "warn" : "neutral";
    return `<div class="trace-step" style="cursor:pointer" data-trace="${r.trace_id}">
      <div class="t-comp">${r.shipment_id}</div>
      <div class="t-step">${(r.planner_decision.actions||[]).join(", ")} <span class="muted">p=${r.recovery_probability ?? '-'}</span></div>
      <div class="t-meta"><span class="badge ${cls}">${st}</span></div>
    </div>`;
  }).join("") : '<p class="muted">No agent runs yet.</p>';
  $$("#runList [data-trace]").forEach((el) => el.addEventListener("click", () => loadTrace(el.dataset.trace)));
  if (!selectedTrace && runs.length) loadTrace(runs[0].trace_id);
}
async function loadTrace(traceId) {
  selectedTrace = traceId;
  try {
    const t = await getJSON("/api/v1/traces/" + traceId);
    const t0 = new Date(t.steps[0].ts).getTime();
    $("#traceView").innerHTML = `<div class="muted mono" style="margin-bottom:8px">trace_id: ${traceId}</div>` +
      t.steps.map((s) => {
        const dt = ((new Date(s.ts).getTime() - t0)).toFixed(0);
        const cls = /BLOCK|FAIL|INVALID/.test(s.status) ? "bad" : /ALLOW|OK|VALID/.test(s.status) ? "ok" : "neutral";
        return `<div class="trace-step"><div class="t-comp">${s.component}</div><div class="t-step">${s.step} ${s.detail ? '<span class="muted">'+s.detail+'</span>' : ''}</div><div class="t-meta"><span class="badge ${cls}">${s.status}</span> +${dt}ms</div></div>`;
      }).join("");
  } catch (e) { $("#traceView").innerHTML = '<p class="muted">Trace not found.</p>'; }
}

/* ---------------- dlq ---------------- */
async function refreshDLQ() {
  const d = await getJSON("/api/v1/dlq?limit=50");
  $("#dlqKpis").innerHTML = [
    kpi("Unresolved", fmt(d.unresolved), "in quarantine", d.unresolved > 0 ? "warn" : "good"),
    kpi("Total Quarantined", fmt(d.total), "never deleted"),
  ].join("");
  const head = `<tr><th>Event</th><th>Producer</th><th>Failure</th><th>Reason</th><th>Retries</th><th>Resolved</th></tr>`;
  $("#dlqTable").innerHTML = head + (d.records.length ? d.records.map((r) =>
    `<tr><td class="mono">${r.event_id}</td><td>${r.producer}</td><td><span class="badge bad">${r.failure_type}</span></td>
     <td class="muted" style="max-width:320px">${r.failure_reason}</td><td>${r.retry_count}</td>
     <td>${r.resolved ? '<span class="badge ok">yes</span>' : '<span class="badge warn">no</span>'}</td></tr>`
  ).join("") : '<tr><td colspan="6" class="muted">DLQ empty.</td></tr>');
}

/* ---------------- architecture ---------------- */
function renderArch() {
  const stages = [
    "Synthetic Order + Courier generators",
    "FastAPI ingestion (HTTP stays healthy)",
    "Event bus (Redpanda / in-process) — topics: shipment.raw · normalized · dlq · feature.updated · prediction.completed · agent.*",
    "Data-contract validator (parse_v1 / parse_v2)  →  DLQ on drift",
    "Normalizer → PostgreSQL / SQLite",
    "Feature engineering + freshness → LogisticRegression (recovery_model_v1)",
    "Rule-based agent planner",
    "Guardrail engine → ALLOW · BLOCK · REQUIRE_APPROVAL",
    "Mock tools (WhatsApp / voice / reattempt) + audit log",
  ];
  $("#archPanel").innerHTML =
    `<div class="lineage">` +
    stages.map((s, i) => `<div class="node">${s}</div>${i < stages.length - 1 ? '<div class="conn">↓</div>' : ""}`).join("") +
    `</div><p class="desc" style="margin-top:14px">Surrounding the pipeline: structured JSON logs, propagated trace IDs, Prometheus metrics, data-quality monitoring, incident detection, DLQ replay and recovery. Full Mermaid diagram in the README.</p>`;
}

/* ---------------- merchant ---------------- */
async function refreshMerchant() {
  const m = await getJSON("/api/v1/merchant/summary");
  $("#merchantAnswer").innerHTML = `<h3>Why are my deliveries failing today?</h3>
    <p style="font-size:15px;line-height:1.6">${m.answer}</p>
    <div class="kpi-grid">
      ${kpi("NDRs today", fmt(m.ndr_count), "")}
      ${kpi("High priority", fmt(m.high_priority_ndrs), "")}
      ${kpi("Recoverable GMV", rupee(m.expected_recoverable_gmv), "order value × p(recovery)", "accent")}
      ${kpi("Top courier", m.largest_courier_concentration.courier_id, m.largest_courier_concentration.count + " NDRs")}
      ${kpi("Top pincode", m.largest_geographic_concentration.pincode, m.largest_geographic_concentration.count + " NDRs")}
    </div>`;
  const head = `<tr><th>Shipment</th><th>Courier</th><th>Pincode</th><th>Order value</th><th>p(recovery)</th><th>Recoverable GMV</th></tr>`;
  $("#merchantTable").innerHTML = head + (m.recommended_priority_orders.length ? m.recommended_priority_orders.map((o) =>
    `<tr><td class="mono">${o.shipment_id}</td><td>${o.courier_id}</td><td>${o.pincode}</td><td>${rupee(o.order_value)}</td>
     <td><b>${o.recovery_probability}</b></td><td>${rupee(o.expected_recoverable_gmv)}</td></tr>`
  ).join("") : '<tr><td colspan="6" class="muted">No NDR predictions yet.</td></tr>');
}

/* ---------------- orchestration ---------------- */
async function refreshActive() {
  try {
    if (activeSection === "incidents") await refreshIncidents();
    else if (activeSection === "quality") await refreshQuality();
    else if (activeSection === "ml") await refreshML();
    else if (activeSection === "traces") await refreshTraces();
    else if (activeSection === "dlq") await refreshDLQ();
    else if (activeSection === "arch") renderArch();
    else if (activeSection === "merchant") await refreshMerchant();
  } catch (e) { /* transient */ }
}
async function refreshAll() {
  try {
    const m = await refreshPills();
    await refreshOverview(m);
    await refreshActive();
  } catch (e) { /* backend warming up */ }
}

async function syncRollout() {
  try { const h = await getJSON("/api/v1/system/health"); $("#rolloutSelect").value = h.agent_rollout; } catch (e) {}
}

renderArch();
refreshAll();
syncRollout();
setInterval(refreshAll, 2500);
