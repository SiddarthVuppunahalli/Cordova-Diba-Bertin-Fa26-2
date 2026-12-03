# Local Orchestration dashboard

Run from the repository root with the runtime and test extras installed:

```powershell
python -m pip install -e ".[runtime,test]"
python -m examples.orchestration_dashboard
```

The launcher opens http://127.0.0.1:8080/dashboard. Keep the terminal running;
Ctrl+C stops the API and local contract stubs. Use `--port 8086` if the default
port is occupied, or `--no-browser` to open the printed URL yourself.

This is a local simulation: upstream repository facts, affected workspaces,
membership, and risk assessments are fabricated. Routing, SQLite persistence,
authenticated HTTP lookups, delivery attempts, and durable consumer receipts use
the actual Orchestration implementation. No external notifications are sent.

## Walkthrough

1. Select **Targeted alert** under **Candidate finding**. Keep risk 75 and
   threshold 70, then click **Submit finding**. Inspect the decision reason,
   preserved evidence references, and pending alert.
2. Click **Repeat last submission**. Decision and alert IDs remain unchanged.
3. Click **Process next alert**. The local test consumer records a durable receipt.
   **Consumer accepted** does not mean channel delivery or human acknowledgement.
4. Submit **Below the alert threshold**, then **Missing admitted evidence**.
   They produce context-only and needs-more-evidence decisions without new alerts.
5. Submit **Membership revoked after routing**, then process its alert. The fresh
   membership check blocks handoff. Click **Restore services**, select the blocked
   alert, click **Retry delivery**, then **Process next alert**. Inspect both
   attempts and the operator action under **Evidence & delivery audit**.
6. Submit **Notification service outage**, then process the alert. A real failed
   HTTP attempt schedules a retry. Restore services, wait until the alert is due,
   then process again. To demonstrate exhaustion, leave the service offline and
   process each due retry; after exhaustion use **Retry delivery** to recover.

The worker processes the oldest due alert, which may differ from the selected
row. Worker polling is manual. UI data refreshes every two seconds. Controls
affect simulated upstream services; select a preset before making custom control
changes because presets reset those fields. **Submit finding** applies the visible
controls before routing.

All alert rows and selected-alert audit history are retrieved in pages of 100;
filters apply to the full loaded queue. This favors inspectability for a small
local demo, rather than production-scale browsing. Recent decisions show the
latest 20. A below-threshold input's risk score is retained only in the current
browser session; a reload may show **Not retained** for that score.

## Persistence and boundaries

By default, durable history lives in `.agent-local/orchestration/dashboard-state`.
Use `--directory PATH` for a separate demo history. Restarting preserves decisions,
attempts, and receipts but resets simulated service controls. No reset/delete
control erases history. The launcher generates new ephemeral credentials on each
run; they are not printed, placed in URLs, or saved in browser storage.

The ordinary application factory and production CLI do not install dashboard or
simulation routes. The dedicated demo launcher binds to loopback and checks host,
origin, custom headers, and bearer credentials. It accepts no external service
URLs or real service credentials. See the
[dashboard contract](../../agent/contracts/orchestration-dashboard.md).

## Validation

```powershell
python -m unittest discover -s tests -v
node --test tests/orchestration_dashboard_ui.test.cjs
python -m examples.orchestration_dashboard --help
git diff --check
```

Node is used only for the frontend regression checks; the dashboard has no Node
runtime or frontend build dependency. The JavaScript checks cover pagination
beyond 100 records, queue availability, exact page boundaries, and failed pages.

If the Python suite stalls before the first async test, check whether the local
Python environment can create a loopback socket pair. Python 3.10 on Windows uses
TCP loopback for asyncio initialization; restricted execution environments may
block it. Do not interpret a stalled suite as a pass or disable authorization to
work around it. Run the complete proof in the normal local terminal.
