(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const state = { snapshot: null, deliveries: [], selectedDecision: null, selectedAlert: null,
    lastPayload: null, submissions: new Map(), busy: false, connected: false, auditSequence: 0 };
  let apiToken = null;
  let prefix = null;
  let refreshing = false;
  const descriptions = {
    normal: "Route a supported finding, then process its queued alert.",
    below: "A supported finding below the repository threshold stays context-only. No alert is created.",
    missing: "Simulated Shared Context cannot resolve the admitted reference. Routing asks for more evidence.",
    revoked: "Route as a member, then revoke membership before handoff. Process the alert to see it blocked.",
    outage: "Route normally while the simulated Notification service is offline. Process attempts to inspect retries."
  };
  const labels = { alerts_created: "Alert created", context_only: "Context only",
    needs_more_evidence: "More evidence needed", rejected: "Rejected", accepted: "Consumer accepted",
    pending: "Pending", in_flight: "In flight", failed: "Retries exhausted", blocked: "Access blocked" };

  function node(tag, text, className) {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = String(text);
    if (className) element.className = className;
    return element;
  }
  function pretty(value) { return JSON.stringify(value, null, 2); }
  function time(value) {
    if (!value) return "—";
    const date = new Date(typeof value === "number" ? value * 1000 : value);
    return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString(undefined,
      { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" });
  }
  function shortId(value) { return value.length > 18 ? value.slice(0, 8) + "…" + value.slice(-4) : value; }
  function color(status) {
    if (["alerts_created", "accepted"].includes(status)) return "green";
    if (["pending", "in_flight", "needs_more_evidence"].includes(status)) return "amber";
    if (["failed", "blocked", "rejected"].includes(status)) return "red";
    return "blue";
  }
  function badge(status, text) { return node("span", text || labels[status] || status, "pill " + color(status)); }
  function notify(message, error = false) {
    $("notice").textContent = message;
    $("notice").className = "notice" + (error ? " error" : "");
    $("notice").hidden = false;
  }
  function connectivity(connected) {
    state.connected = connected;
    $("connection-label").textContent = connected ? "Connected to local backend" : "Backend unavailable";
    $("connection-dot").className = "connection-dot " + (connected ? "online" : "offline");
    $("reconnect").hidden = connected;
    updateButtons();
  }
  function updateButtons() {
    const ready = Boolean(apiToken) && state.connected && !state.busy;
    for (const id of ["submit-finding", "apply-controls", "restore-services"]) $(id).disabled = !ready;
    $("repeat-finding").disabled = !ready || !state.lastPayload;
    $("process-worker").disabled = !ready || !state.snapshot?.counts.queued;
    const selected = state.deliveries.find((item) => item.alert_id === state.selectedAlert);
    $("retry-alert").disabled = !ready || !selected || !["failed", "blocked"].includes(selected.status);
  }
  async function request(path, { method = "GET", body, bootstrap = false } = {}) {
    const headers = { "X-InSync-Demo": "1" };
    if (apiToken && !bootstrap) headers.Authorization = "Bearer " + apiToken;
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const response = await fetch(path, { method, headers, cache: "no-store", credentials: "omit",
      body: body === undefined ? undefined : JSON.stringify(body) });
    let result;
    try { result = await response.json(); } catch (_) { throw new Error("The backend returned an unreadable response."); }
    if (!response.ok) throw new Error("HTTP " + response.status + ": " + (result.detail || "Request could not be completed."));
    return result;
  }
  async function requestAllItems(path) {
    const items = [];
    for (let offset = 0; ; offset += 100) {
      const page = await request(path + "?limit=100&offset=" + offset);
      items.push(...page.items);
      if (page.items.length < 100) return { items };
    }
  }
  function readControls() {
    const threshold = Number($("threshold").value);
    if (!Number.isInteger(threshold) || threshold < 0 || threshold > 100 || $("threshold").value === "") {
      throw new Error("Choose a repository threshold from 0 to 100.");
    }
    return { membership: $("membership").value, evidence: $("evidence-service").value,
      notification: $("notification-service").value, threshold };
  }
  function writeControls(controls) {
    $("membership").value = controls.membership;
    $("evidence-service").value = controls.evidence;
    $("notification-service").value = controls.notification;
    $("threshold").value = controls.threshold;
  }
  async function applyControls(controls = readControls()) {
    const result = await request("/demo/controls", { method: "POST", body: controls });
    writeControls(result);
    return result;
  }
  async function action(operation) {
    if (state.busy || !state.connected) return;
    state.busy = true;
    updateButtons();
    try { await operation(); await refresh(true); }
    catch (error) { notify(error.message || "The operation could not complete.", true); }
    finally { state.busy = false; updateButtons(); }
  }
  function selectedDecision() {
    return state.snapshot?.decisions.find((item) => item.decision_id === state.selectedDecision) || null;
  }
  function step(id, label, style) {
    $("flow-" + id).className = "flow-step" + (style ? " " + style : "");
    $("flow-" + id + "-label").textContent = label;
  }
  function renderDecision() {
    const decision = selectedDecision();
    if (!decision) return;
    const status = $("decision-status");
    status.textContent = labels[decision.status] || decision.status;
    status.className = "pill " + color(decision.status);
    $("decision-explanation").textContent = decision.explanation;
    const retained = state.submissions.get(decision.decision_id);
    const score = retained?.payload.risk_assessment.score ?? decision.alerts[0]?.score;
    $("decision-score").textContent = (score ?? "Not retained") + " / " + (decision.policy?.alert_threshold ?? "No policy");
    $("decision-reason").textContent = decision.reason_code;
    $("decision-rule").textContent = decision.rule_id + " · " + decision.rule_version;
    $("decision-time").textContent = time(decision.decided_at);
    $("flow-caption").textContent = shortId(decision.finding_id || decision.decision_id);
    step("input", "Finding recorded", "done");
    step("routing", labels[decision.status], decision.status === "alerts_created" ? "done" :
      decision.status === "context_only" ? "done" : "stopped");
    const alert = decision.alerts[0];
    const delivery = alert ? state.deliveries.find((item) => item.alert_id === alert.alert_id) : null;
    step("outbox", delivery ? labels[delivery.status] : "No alert created",
      delivery ? (["failed", "blocked"].includes(delivery.status) ? "stopped" : delivery.status === "accepted" ? "done" : "waiting") : "");
    step("receipt", delivery?.receipt ? "Durable acceptance recorded" : "No consumer receipt", delivery?.receipt ? "done" : "");
    $("decision-json").textContent = pretty(decision);
    const facts = $("provenance");
    facts.replaceChildren();
    function fact(label, value) {
      const row = node("div"); row.append(node("dt", label), node("dd", value)); facts.append(row);
    }
    fact("Finding", decision.finding_id || "—");
    fact("Decision", decision.decision_id);
    const claim = alert?.claim_refs[0];
    if (claim) {
      fact("Claim", claim.claim_id); fact("Manifest", claim.manifest_id);
      fact("Verification decision", claim.decision_id); fact("Effective level", claim.verification_level);
      fact("Evidence", claim.evidence_ids.join(", "));
      $("provenance-note").textContent = "Admitted-reference identifiers preserved in the alert. Shared Context authority is simulated.";
    } else {
      fact("Input evidence links", decision.evidence.map((item) => item.claim_id + " / " + item.evidence_id).join(", ") || "None");
      $("provenance-note").textContent = "This decision emitted no admitted alert projection. Listed evidence links are routing inputs, not new verified facts.";
    }
  }
  function nextStep(delivery) {
    if (delivery.status === "accepted") return "Receipt recorded";
    if (delivery.status === "blocked") return "Restore access + retry";
    if (delivery.status === "failed") return "Restore service + retry";
    if (delivery.status === "in_flight") return "Worker lease active";
    const seconds = Math.ceil((new Date(delivery.available_at).getTime() - Date.now()) / 1000);
    return seconds > 0 ? "Retry in " + seconds + "s" : "Ready for worker";
  }
  function renderQueue() {
    const filter = $("queue-filter").value;
    const rows = state.deliveries.filter((item) => filter === "all" || item.status === filter);
    const body = $("queue-body"); body.replaceChildren();
    for (const item of rows) {
      const row = node("tr");
      if (item.alert_id === state.selectedAlert) row.className = "queue-selected";
      const first = node("td"); const link = node("button", shortId(item.alert_id), "alert-link");
      link.type = "button"; link.dataset.alert = item.alert_id; link.title = item.alert_id;
      first.append(link, node("small", "workspace-consumer"));
      const status = node("td");
      status.append(badge(item.status, item.status === "pending" && item.attempts ? "Retry scheduled" : undefined));
      row.append(first, status, node("td", item.attempts + " / " + item.max_attempts), node("td", nextStep(item)));
      body.append(row);
    }
    $("queue-empty").hidden = rows.length !== 0;
    $("queue-empty").querySelector("strong").textContent = state.deliveries.length && !rows.length ? "No alerts match this state" : "No alerts queued";
    updateButtons();
  }
  function render() {
    const snapshot = state.snapshot;
    for (const key of ["decisions", "queued", "accepted", "attention"]) $("count-" + key).textContent = snapshot.counts[key];
    $("nav-queued").textContent = snapshot.counts.queued;
    $("updated").textContent = "Updated " + new Date(snapshot.updated_at).toLocaleTimeString();
    $("consumer-count").textContent = snapshot.consumer_receipts + " durable receipt(s) in the local test consumer";
    const history = $("decision-history"); history.replaceChildren();
    if (!snapshot.decisions.length) history.append(node("option", "No decisions yet"));
    for (const item of snapshot.decisions) {
      const option = node("option", labels[item.status] + " · " + time(item.decided_at));
      option.value = item.decision_id; history.append(option);
    }
    if (state.selectedDecision) history.value = state.selectedDecision;
    renderDecision(); renderQueue();
  }
  async function refreshAudit() {
    const sequence = ++state.auditSequence;
    const delivery = state.deliveries.find((item) => item.alert_id === state.selectedAlert);
    const container = $("attempt-list");
    if (!delivery) {
      container.replaceChildren(node("p", "No alert selected. Routing must create an alert before delivery can begin.", "attempt-empty"));
      return;
    }
    $("selected-alert-label").textContent = delivery.alert_id + " · " + labels[delivery.status];
    const root = prefix + "/deliveries/" + encodeURIComponent(delivery.alert_id);
    const [attempts, actions] = await Promise.all([requestAllItems(root + "/attempts"), requestAllItems(root + "/operator-actions")]);
    if (sequence !== state.auditSequence) return;
    container.replaceChildren();
    if (!attempts.items.length) container.append(node("p", "No delivery attempts yet. Process the next alert to create an attempt.", "attempt-empty"));
    for (const attempt of attempts.items) {
      const row = node("div", undefined, "attempt-item");
      const content = node("div", undefined, "attempt-content");
      const heading = node("div"); heading.append(node("strong", attempt.reason), badge(attempt.outcome));
      content.append(heading, node("small", time(attempt.started_at) + " · " + attempt.rule_id + " / " + attempt.rule_version));
      row.append(node("span", attempt.attempt_number, "attempt-number"), content); container.append(row);
    }
    for (const entry of actions.items) container.append(node("p", "Operator retry · " + entry.actor_id + " · " + entry.reason, "operator-note"));
    if (delivery.receipt) container.append(node("p", "Receipt " + shortId(delivery.receipt.receipt_id) + " · " + time(delivery.receipt.accepted_at), "operator-note"));
  }
  async function refresh(force = false) {
    if (!apiToken || refreshing || (state.busy && !force)) return;
    refreshing = true;
    try {
      const snapshot = await request("/demo/state");
      const queue = await requestAllItems(prefix + "/deliveries");
      state.snapshot = snapshot; state.deliveries = queue.items.reverse();
      if (!snapshot.decisions.some((item) => item.decision_id === state.selectedDecision)) state.selectedDecision = snapshot.decisions[0]?.decision_id || null;
      if (!state.deliveries.some((item) => item.alert_id === state.selectedAlert)) state.selectedAlert = state.deliveries[0]?.alert_id || null;
      connectivity(true); render(); await refreshAudit();
    } catch (error) {
      connectivity(false);
      if (force) throw error;
    } finally { refreshing = false; }
  }
  function prepareScenario() {
    const scenario = $("scenario").value;
    $("scenario-description").textContent = descriptions[scenario];
    $("risk").value = scenario === "below" ? 40 : 75;
    $("risk-value").textContent = $("risk").value;
    writeControls({ membership: "member", evidence: scenario === "missing" ? "missing" : "available",
      notification: scenario === "outage" ? "offline" : "online", threshold: 70 });
    $("controls-description").textContent = scenario === "revoked" ?
      "This preset revokes membership immediately after routing. Process its alert to observe the fresh check." :
      "Scenario prepared. Submit applies these simulated controls before routing.";
  }
  async function publish(payload) {
    const publication = await request(prefix + "/routing-decisions", { method: "POST", body: payload });
    state.lastPayload = payload;
    state.submissions.set(publication.decision.decision_id, { payload, receipt: publication.receipt });
    state.selectedDecision = publication.decision.decision_id;
    if (publication.decision.alerts.length) state.selectedAlert = publication.decision.alerts[0].alert_id;
    $("input-json").textContent = pretty(payload);
    return publication;
  }

  $("risk").addEventListener("input", () => { $("risk-value").textContent = $("risk").value; });
  $("scenario").addEventListener("change", prepareScenario);
  $("queue-filter").addEventListener("change", renderQueue);
  $("decision-history").addEventListener("change", () => { state.selectedDecision = $("decision-history").value; renderDecision(); });
  $("queue-body").addEventListener("click", (event) => {
    const target = event.target.closest("button[data-alert]");
    if (!target) return;
    state.selectedAlert = target.dataset.alert; renderQueue(); refreshAudit().catch((error) => notify(error.message, true));
  });
  $("submit-finding").addEventListener("click", () => action(async () => {
    await applyControls();
    const candidate = JSON.parse(JSON.stringify(state.template));
    const id = crypto.randomUUID();
    candidate.finding.finding_id = "finding-" + id;
    candidate.finding.idempotency_key = "finding-submission-" + id;
    candidate.risk_assessment.risk_assessment_id = "risk-" + id;
    candidate.risk_assessment.idempotency_key = "risk-submission-" + id;
    candidate.risk_assessment.finding_id = candidate.finding.finding_id;
    candidate.risk_assessment.score = Number($("risk").value);
    const result = await publish(candidate);
    if ($("scenario").value === "revoked" && result.decision.alerts.length) {
      await applyControls({ ...readControls(), membership: "revoked" });
      notify("Alert queued, then simulated membership revoked. Process the alert to see the fresh membership check.");
    } else notify("Routing recorded: " + labels[result.decision.status] + ". The decision and caller receipt are durable.");
  }));
  $("repeat-finding").addEventListener("click", () => action(async () => {
    const prior = state.selectedDecision;
    const result = await publish(state.lastPayload);
    notify("Exact request repeated. Original decision and alert IDs reused" + (prior === result.decision.decision_id ? "; no duplicate alert created." : "."));
  }));
  $("apply-controls").addEventListener("click", () => action(async () => { await applyControls(); notify("Local simulation controls applied. Existing decisions and audits are unchanged."); }));
  $("restore-services").addEventListener("click", () => action(async () => {
    await applyControls({ ...state.snapshot.controls, membership: "member", evidence: "available", notification: "online" });
    notify("Simulated services restored. Failed or blocked alerts still require an explicit retry.");
  }));
  $("process-worker").addEventListener("click", () => action(async () => {
    const result = await request("/demo/worker", { method: "POST", body: {} });
    if (result.delivery) {
      state.selectedAlert = result.delivery.alert_id;
      notify("Worker attempt recorded: " + labels[result.delivery.status] + " · " + result.delivery.last_reason + ".");
    } else notify("No alert is due yet. Scheduled retries become eligible at their recorded time.");
  }));
  $("retry-alert").addEventListener("click", () => action(async () => {
    const headers = { Authorization: "Bearer " + apiToken, "Content-Type": "application/json", "Idempotency-Key": "demo-recovery-" + crypto.randomUUID() };
    const response = await fetch(prefix + "/deliveries/" + encodeURIComponent(state.selectedAlert) + "/retry", {
      method: "POST", headers, cache: "no-store", credentials: "omit",
      body: JSON.stringify({ reason: "Explicit recovery from the local demo dashboard", additional_attempts: 1 }) });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Retry command failed.");
    notify("Operator retry recorded. The alert is pending again; process the next alert to hand it off.");
  }));
  async function connect() {
    try {
      const session = await request("/demo/session", { bootstrap: true });
      apiToken = session.api_token; prefix = "/v1/repositories/" + encodeURIComponent(session.repository_id);
      state.template = session.candidate;
      $("finding-summary").textContent = session.candidate.finding.summary;
      await refresh(true);
      if (state.snapshot) writeControls(state.snapshot.controls);
    } catch (error) { connectivity(false); notify("Could not connect to the local demo. " + error.message, true); }
  }
  $("reconnect").addEventListener("click", connect);
  connect();
  setInterval(() => { if (apiToken) refresh(); }, 2000);
})();
