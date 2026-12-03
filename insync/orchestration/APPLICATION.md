# Running the Orchestration application

The API, worker, and Notification HTTP adapter wrap the existing core. The shipped
configuration is explicitly **development-only**, with fabricated Shared Context,
repository policy, and membership fixtures. It must not be presented as live
repository verification. Credentials are supplied through environment variables.

## Quick end-to-end demonstration

Run from the repository root. Runtime packages are already available in the
current environment. For a new environment:

```powershell
python -m pip install -e ".[runtime,test]"
```

```powershell
python -m examples.orchestration_application_demo
```

This starts a real loopback API and a clearly marked local Notification test
server, creates temporary unprinted credentials, submits a finding over HTTP,
runs the worker through the HTTP Notification adapter, checks the accepted
receipt and attempt audit, and proves duplicate API submission is idempotent.
Both servers stop and temporary files are removed when it finishes. No external
messages are sent.

## Persistent development server

Generate a service credential in the shell where the server will run. Config
contains only its environment-variable name, never its value:

```powershell
$env:INSYNC_DEV_API_TOKEN = python -c "import secrets; print(secrets.token_urlsafe(32))"
python -m insync.orchestration.app serve --config examples/fixtures/orchestration-app.json --allow-test-adapters
```

The server listens on 127.0.0.1:8080. All endpoints except /healthz require a bearer
credential and explicit repository/operation grants. Non-loopback development
binding is refused. Ctrl+C stops the server. The fixture config stores local state
under `.agent-local/orchestration/runtime/`, which is ignored by Git. Paths in
configuration resolve relative to the configuration file.

In another shell, the worker uses the same config and database. The test-inbox
mode does not need the API credential; it sends no messages:

```powershell
python -m insync.orchestration.app worker --config examples/fixtures/orchestration-app.json --allow-test-adapters --once
```

Omit --once for continuous polling (default 1s, configurable via --poll-interval).
Ctrl+C stops the loop. --once attempts at most one due alert, including a retry;
it does not wait for a future scheduled item. Inspect delivery state for the result.

## Calling the API

In a client shell with the same INSYNC_DEV_API_TOKEN configured:

```powershell
$requestHeaders = @{ Authorization = "Bearer $env:INSYNC_DEV_API_TOKEN" }
$routingBody = Get-Content examples/fixtures/routing-request.json -Raw
$publication = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8080/v1/repositories/repository-demo/routing-decisions -Headers $requestHeaders -ContentType application/json -Body $routingBody
$publication.decision.status
Invoke-RestMethod -Uri http://127.0.0.1:8080/v1/repositories/repository-demo/deliveries -Headers $requestHeaders
```

Publication success acknowledges a committed routing decision/caller receipt,
not verification, channel delivery, or human acknowledgement. Exact retries
reuse the decision and actor receipt. Changed content under the same analysis
submission keys returns 409. To evaluate revised evidence, use new producer keys.

| API path after /v1/repositories/{repository_id} | Permission |
|---|---|
| POST /routing-decisions | routing:submit |
| GET /routing-decisions/{decision_id} | routing:read |
| GET /deliveries and /deliveries/{alert_id} | delivery:read |
| GET /deliveries/{alert_id}/attempts | delivery:read |
| GET /deliveries/{alert_id}/operator-actions | delivery:read |
| POST /deliveries/{alert_id}/retry | delivery:retry |

List endpoints take limit (1..100) and offset. Deliveries may also filter status.
Operator retries require an Idempotency-Key and a closed JSON body:

```json
{"reason":"Consumer recovered","additional_attempts":1}
```

Identical operator requests return the original actor-linked action and current
delivery state without adding budget again. Changed content under the same key
returns 409. Only failed/blocked items accept a new retry action. Different
credentials can be configured with separate repository and permission grants.
Restart to apply credential rotation/grant changes in the bootstrap adapter.

## Configuring an HTTP Notification service

Replace the notification object in a private copy of the development config:

```json
{
  "type":"http",
  "endpoint":"https://your-notification-service.example/v1/accept",
  "token_env":"INSYNC_NOTIFICATION_TOKEN",
  "timeout_seconds":5,
  "allow_insecure_loopback":false
}
```

This is a placeholder endpoint; none is inferred or contacted at startup. Supply
the environment credential only when intentionally connecting a trusted service.
The service must implement the provisional durable receipt contract and preserve
stable idempotency semantics. The adapter requires TLS, does not follow redirects
or discover ambient proxies, bounds the receipt, and checks its correlation.
Loopback HTTP requires explicit development opt-in. Transport timeout must remain
shorter than the persisted alert's delivery lease, including older queued alerts.
The current standard-library timeout is per socket operation; a hard total
request deadline for a slowly streaming peer remains production hardening work.

## Integration limits and storage upgrade

The bootstrap bearer authenticator is behind AuthenticationPort. A future identity
provider can replace it. Authoritative upstream services must still be supplied;
production create_app rejects marked test adapters and non-durable storage. The
CLI now also supports explicit HTTP integration/production composition through
build_runtime; see [INTEGRATION.md](INTEGRATION.md). The original development
factory remains fixture-only. This is not a complete production deployment or a
production Notification service.

Opening a schema-v1 database transactionally migrates it to v2. Existing decisions,
outbox entries, attempts, and operator records survive; historical operator rows
are labeled local-operator. New rows record authenticated actors and request keys.
No historical routing payload is rewritten. Application receipts commit after the
decision: a receipt-write failure returns 503, and a retry recovers that decision.

Structured logs contain request IDs, route templates, status, duration, and worker
attempt metadata. Authorization headers, bodies, query strings, raw exception
text, and credentials are excluded. HTTP validation/errors are sanitized.

Run the complete proof:

```powershell
python -m unittest discover -s tests -v
python -m examples.orchestration_application_demo
python -m examples.orchestration_integration_demo
python -m insync.orchestration.app --help
```

Assumptions O-A18..O-A23 and exact HTTP/error/receipt semantics are documented in
[`orchestration-application.md`](../../agent/contracts/orchestration-application.md).
