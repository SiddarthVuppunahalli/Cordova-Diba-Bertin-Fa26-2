# Local Orchestration dashboard - provisional demo contract

DEC-018 adds an inspectable local demo around existing routing/delivery APIs.
This is not a production administration UI, new evidence authority, evaluation
layer, or separate service vertical. All repository facts are explicitly fake
contract-stub data; Orchestration, HTTP transports, and SQLite records are real.

## Composition and access

Only the dedicated dashboard launcher installs dashboard/demo routes. The normal
create_app and CLI serve retain no dashboard bootstrap or simulation controls.
Installation requires explicit demo opt-in, a test-only controller, a non-production
runtime, and a loopback HTTP origin. Host and client address are checked; an Origin
header, when present, must match. Controls reject cross-origin requests. There is
no CORS allowlist or wildcard enabling another website to read the bootstrap.

GET /dashboard serves a static shell; assets are a fixed allowlist. No credentials
or repository records are embedded. GET /demo/session requires X-InSync-Demo: 1
and the host/origin guard, returning the local-only API credential, repository,
and candidate template. A cross-origin browser script cannot send that header
without an unsupported preflight. The credential stays in JS memory, never in
URLs, console output, localStorage, sessionStorage, or static HTML. The launcher
does not accept real external service credentials or arbitrary upstream URLs.

All other /demo routes require the same custom header/host/origin guard plus the
ephemeral bearer credential. Normal routing, reading, and operator mutations use
the existing /v1 API and its repository/permission checks. The demo token grants
only the fixture repository. Responses are no-store and use a restrictive local
Content Security Policy; no external fonts/scripts/assets or raw HTML rendering
of backend values are needed.

## Demo-only endpoints

| Endpoint | Purpose |
|---|---|
| GET /demo/state | Current simulated controls, fixture metadata, repository-scoped recent decisions, durable counts, and test consumer receipt count. |
| POST /demo/controls | Closed JSON for membership (member/revoked/unknown), evidence (available/missing), notification (online/offline), threshold (integer 0..100). |
| POST /demo/worker | Empty JSON object; process at most one due item using the actual DeliveryWorker and HTTP adapters. |

Mutation bodies are bounded to 8 KiB. Simulation control state is local to the
running demo and resets at restart; routing/delivery/audit records persist in
SQLite. There is no delete/reset-database control. Worker polling is manual so
pending, retry, accepted, and blocked states can be inspected. Failure recovery
uses the existing authenticated operator retry endpoint with a new request key.

## UI behavior

Show a persistent simulation label, scenario selection, editable candidate risk,
repository threshold, routing status/reason, scoped evidence/provenance, alert
queue, attempts, and operator actions. Backend values are rendered as text, not
injected HTML. Below-threshold/missing-evidence decisions show no alert, and an
accepted receipt never claims channel delivery or human acknowledgement.

The queue and selected-alert audits are fetched through paginated authenticated
APIs without silently dropping older alerts or newer attempts. Worker availability
uses the durable queued count. The local UI favors complete history over scale;
its recent-decision selector is explicitly limited to the latest 20 decisions.

Presets: normal alert, below threshold, missing admitted reference, membership
revoked after routing, and Notification outage. Each new submission gets new
producer IDs/keys; repeat reuses the exact previous request to show idempotency.
Revocation preset first routes as a member, then changes stub membership before
manual worker processing. Restoring services does not overwrite prior decisions
or erase delivery attempts. Unknown membership remains unknown, never permission.

## Assumptions

| ID | Assumption | Replacement point |
|---|---|---|
| O-A29 | Static same-origin HTML/CSS/JS with no frontend build. | Dashboard asset/serving adapter; core unchanged. |
| O-A30 | Demo-only bootstrap shares an ephemeral fixture-scoped API token to JS memory. | Explicit launcher/session adapter; never install in production. |
| O-A31 | Manual worker poll and 2-second state refresh make transitions inspectable. | Demo UI/launcher; production worker remains separate. |
| O-A32 | Local SQLite persists history; simulated controls reset and all network peers are loopback stubs. | Demo launcher/state directory; no live facts or messages implied. |
