# Orchestration application boundary - provisional v1

DEC-016 adds application adapters around unchanged routing/delivery 0.1 contracts.
The HTTP API is v1; no framework objects enter domain contracts or dependency ports.

## Authentication and authorization

Every endpoint except GET /healthz requires exactly one Authorization: Bearer
header. AuthenticationPort returns a Principal with a stable subject_id, explicit
repository grants, and permissions. Missing/bad credentials produce 401; a missing
permission/repository grant produces 403 before parsing bodies or changing state.
Environment-backed service tokens are the bootstrap adapter: minimum 32 printable
non-whitespace characters, unique per principal; only hashes are retained in the
authenticator. Config names environment variables, never token values. Startup
fails if credentials are missing, duplicated, or invalid.

Permissions: routing:submit, routing:read, delivery:read, delivery:retry. Grants
authorize API callers; recipient repository membership remains the registration
port's separate responsibility. Grant changes/token rotation require restarting
this bootstrap composition; a future identity-provider adapter may check live.

## Endpoints

Prefix: /v1/repositories/{repository_id}.

| Method and suffix | Permission | Behavior |
|---|---|---|
| POST /routing-decisions | routing:submit | Accept a strict RoutingRequest matching the path repository. Return decision plus durable caller receipt. |
| GET /routing-decisions/{decision_id} | routing:read | Return only a decision in the granted repository, otherwise 404. |
| GET /deliveries | delivery:read | Paginated list (limit 1..100, offset >=0); optional known state filter. |
| GET /deliveries/{alert_id} | delivery:read | Return repository-scoped current delivery state or 404. |
| GET /deliveries/{alert_id}/attempts | delivery:read | Paginated attempt audit, after checking alert scope. |
| GET /deliveries/{alert_id}/operator-actions | delivery:read | Paginated authenticated/local operator audit. |
| POST /deliveries/{alert_id}/retry | delivery:retry | Body has exactly reason and additional_attempts (1..1000). Requires Idempotency-Key header. |

POST routing normally returns 200: a committed routing decision, not successful
verification or Notification delivery. Submission-key content conflict returns
409 with its durable rejection decision. Transport-malformed JSON is 400;
unsupported DTO shape/version is 422; body >1 MiB is 413; non-JSON content is 415.
Path/payload repository mismatch is 403. Duplicate JSON fields and non-finite
numbers are rejected. Bodies are streamed with an actual-byte limit, not merely
trusted Content-Length. Invalid JSON/validation/errors never echo input or secrets.
Production OpenAPI/docs endpoints are not exposed by this initial application.

A routing response includes a committed application receipt: receipt_id,
repository_id, decision_id, actor_id, received_at, durable=true. Retries by the
same actor for the same decision reuse that receipt. The routing and application
receipt commits are separate local transactions: if receipt recording fails, no
HTTP success is returned; retry recovers the original committed decision before
recording the missing caller receipt. No distributed transaction is introduced.

Operator retries bind (actor_id, repository_id, Idempotency-Key) to alert, reason,
and attempt budget. Identical retries return the original action; changed content
under that key returns 409. The action records actor, request key, time, reason,
and budget in the same transaction as requeueing. The response includes that
immutable action and current delivery state. An accepted/pending/in-flight item
cannot be newly requeued; original request retries remain idempotent.

Unexpected dependency failures return sanitized 500; transient SQLite failures
return 503. Neither is an acknowledgement. Logs contain only server-generated
request IDs, route templates, status, duration, and bounded event identifiers;
no headers, bodies, query strings, exception text, tokens, or source.

## Composition and worker

The CLI reads closed JSON configuration with explicit development mode, local
database paths, upstream fixture metadata, auth principal grants, Notification
adapter selection, and delivery policy. Fixtures are loaded only with an explicit
--allow-test-adapters flag. The health response advertises test composition.
Production/integration create_app composition rejects marked test adapters and
non-durable storage. build_runtime now selects explicit HTTP-only composition
under `orchestration-upstreams.md`; fixture-based development remains opt-in.
There is no silently permissive production fallback.

CLI serve binds 127.0.0.1 by default and refuses non-loopback CLI binding.
The worker runs separately against the same file-backed database. --once attempts
at most one due item; continuous mode polls with bounded configurable intervals
and exits cleanly on Ctrl+C. Unexpected adapter defects stop the worker after its
attempt audit, allowing supervisor restart. It never logs raw exception text.

## HTTP Notification adapter

Send Alert JSON by POST to one explicitly configured endpoint, with a bearer
secret read from its configured environment variable and Idempotency-Key equal
to the alert key. TLS certificate verification is enabled, redirects and ambient
proxy discovery are disabled, userinfo/query/fragment in endpoint URLs are refused.
Plain HTTP requires explicit development opt-in and a loopback literal/localhost.
No URL is inferred or contacted during startup.

Timeout is configurable (default 5s) and must be less than the delivery lease.
This standard-library adapter applies a socket-operation timeout, not a hard
end-to-end deadline for a trickling peer. Production hardening should enforce a
total request deadline; lease fencing and consumer dedupe remain necessary.
Response JSON is bounded to 64 KiB; malformed/unsupported receipts are recorded
as delivery.invalid_receipt and retried. Connection failures/timeouts/non-2xx
responses are declared dependency outages and follow the bounded outbox policy.
Redirects never forward credentials. The worker checks receipt correlation again.
A real Notification service still must implement durable idempotent acceptance;
the adapter alone cannot supply that guarantee for a remote service.

## Provisional assumptions

| ID | Assumption | Replacement point |
|---|---|---|
| O-A18 | FastAPI/Uvicorn are optional runtime adapters; the core stays dependency-free. | Runtime extra and app factory. |
| O-A19 | Environment-backed repository-scoped bearer service credentials bootstrap API auth. | AuthenticationPort / future identity provider. |
| O-A20 | Loopback-only development; fixtures require explicit opt-in. | Trusted deployment composition and ingress. |
| O-A21 | 1 MiB request limit; 64 KiB receipt limit; 5s transport timeout. | Adapter configuration and body-limit constants. |
| O-A22 | Caller receipts and actor-scoped retry keys persist in SQLite schema v2. | Store adapter/migration; preserve historical records. |
| O-A23 | Notification endpoint is explicit; no redirects/proxies or inferred live services. | Trusted HTTP transport/deployment configuration. |
