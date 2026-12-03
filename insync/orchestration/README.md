# Orchestration routing and durable handoff

This first slice decides whether an evidence-backed finding should create alerts
for its affected workspaces. It is independently runnable with Python 3.10+ and
the standard library; no installation, API keys, database, or Docker are needed.
Run from the repository root:

```powershell
python -m unittest discover -s tests -v
python -m examples.orchestration_demo
python -m examples.orchestration_delivery_demo
```

For the authenticated API, worker command, and HTTP Notification adapter, see
[`APPLICATION.md`](APPLICATION.md). Its one-command local HTTP walkthrough is:

```powershell
python -m examples.orchestration_application_demo
```

The application uses optional FastAPI/Uvicorn runtime dependencies; the routing
and delivery cores remain standard-library-only.

HTTP adapters for Shared Context, policy, and membership are available with
explicit fixture-free integration/production composition. See
[INTEGRATION.md](INTEGRATION.md) for configurable endpoint proposals and the
one-command all-HTTP contract proof:

```powershell
python -m examples.orchestration_integration_demo
```

The routing-only demo uses **fabricated metadata and explicit non-durable test doubles**. It
does not inspect a repository, prove admission, call a model, or send a message.
The printed result demonstrates routing behavior, not an observed real conflict.

The delivery demo adds real local SQLite persistence with an explicitly test-only
durable Notification inbox. It sends no messages. It demonstrates database reopen,
retry exhaustion, operator recovery, lost receipts, expired leases, stale-worker
fencing, and revoked membership. Its clock advances without sleeping.

By default it uses temporary databases. To keep a run for inspection, choose a
new directory (an existing directory is refused to protect prior data):

```powershell
python -m examples.orchestration_delivery_demo --directory .agent-local/orchestration/demo-run-1
```

## Design

- `insync/contracts/routing.py`: frozen, framework-independent public DTOs and
  closed JSON input validation.
- `service.py`: evidence linkage, repository scope, explicit policy, recipient
  membership, threshold comparison, and audit decisions.
- `ports.py`: Shared Context, configuration, registration, and atomic storage
  boundaries. Neighboring vertical internals are never imported.
- `testing.py`: named fake dependencies and a process-local atomic memory store.
- `sqlite_store.py`: file-backed transactional routing, durable outbox, fenced
  leases, delivery attempts, and explicit operator retries.
- `delivery.py`: one bounded handoff attempt per poll over NotificationPort.
- `testing_delivery.py`: durable idempotent test inbox; never a production adapter.
- `examples/fixtures/routing-request.json`: editable example intake JSON.

`Orchestrator.route(payload)` accepts JSON-shaped dictionaries and returns a
frozen `RoutingDecision`. `insync.contracts.routing.to_dict(result)` produces JSON
output. Results are `alerts_created`, `context_only`, `needs_more_evidence`, or
`rejected`. Only complete, authorized, evidence-supported batches create alerts.
An upstream claim is resolved through Shared Context; a supplied verified flag
cannot bypass this dependency.

The draft contract and assumptions are in
[`agent/contracts/orchestration-routing.md`](../../agent/contracts/orchestration-routing.md).
Risk uses integer 0..100, policy is explicit, equality alerts, and one alert is
created per affected registered workspace. These are reversible assumptions,
not a team-approved final scoring or recipient design.

## Retrying and changing inputs

The finding and assessment producer keys identify a submission within a
repository. Exact retries return the original decision/alerts. Reuse with changed
content is rejected. To reconsider after evidence, membership, or policy changes,
submit with a new producer key; earlier decisions are immutable. JSON object-key
order is irrelevant, while array order must remain stable across retries.

The store serializes same-process concurrent submissions atomically. It records
all local decisions and retains complete alert batches with the decision. It
does not survive process restart or coordinate multiple processes.

That limitation applies to InMemoryRoutingStore. SqliteRoutingStore retains the
same routing boundary, survives reopen/restart, and uses SQLite transactions to
coordinate connections/processes on a local filesystem. Routing decisions and
all alerts commit together before return. It holds a write transaction while
building a new routing result, so upstream lookups must remain bounded. Network
Notification calls happen after commit and outside write transactions.

## Delivery API

Compose `DeliveryWorker(store, notification, membership)` with a trusted
NotificationPort. Call `deliver_one()` to process at most one due alert; None
means nothing was due. The return value is not a delivery acknowledgement.
Inspect `store.get_delivery(alert_id)` or `store.list_deliveries()` for state.

States are pending, in_flight, accepted, failed, and blocked. A matching durable
receipt means consumer acceptance only; it is not channel delivery or a human
response. Membership is checked again before every handoff. Denial blocks the
item. Unknown membership, declared dependency outages, or invalid receipts retry
with bounded exponential backoff. Unexpected adapter exceptions are recorded
with a generic reason, rescheduled, and propagated.

DeliveryPolicy defaults to five attempts, 5-second base delay, 300-second cap, and
60-second lease. A new item's policy is persisted; reopening with a different
default does not reset existing budgets. Failed/blocked items require:

```python
store.retry_failed(alert_id, reason="Consumer recovered", additional_attempts=1, now=clock())
```

Use `list_attempts(alert_id)` and `list_operator_actions(alert_id)` to inspect
persisted audits. Future APIs must authorize operator actions. See the
[delivery contract](../../agent/contracts/orchestration-delivery.md) for assumptions
and receipt semantics. Workers require a bounded transport timeout shorter than
their configured lease in a real adapter; receiver dedupe remains mandatory.

## Integration work still required

For an interactive local walkthrough, see [the dashboard guide](DASHBOARD.md).
It uses the existing HTTP adapters with explicitly simulated upstream services.

1. Agree the provisional DTOs with Conflict Analysis, Shared Context, and
   Notification owners, then version any changes.
2. Agree the proposed upstream endpoints and connect the authenticated HTTP ports
   to authoritative Shared Context, policy, and registration services. The adapters
   and fixture-free runtime composition exist; those services must supply facts.
   Lifecycle remains Shared Context's job.
3. Add a trusted production Notification adapter with idempotent durable receipt,
   channel delivery, and separate human response outcomes.
4. Replace bootstrap service credentials with the team's identity-provider adapter
   and add a PostgreSQL store adapter if deployment requires one. An authenticated
   local API, worker runner, structured request logs, and configured HTTP
   Notification transport are now available; real service composition remains.

There is no production composition or live Notification adapter in this slice.
Future framework and persistence adapters must preserve the public boundaries;
in-memory test adapters must not be selected for production.
