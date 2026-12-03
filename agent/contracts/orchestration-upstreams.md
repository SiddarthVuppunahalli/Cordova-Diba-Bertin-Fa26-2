# Orchestration upstream HTTP ports - provisional 0.1

DEC-017 supplies transport adapters for existing named ports; it does not build
Shared Context, repository registration, or repository policy services. Endpoint
paths below are proposals for the owning teams and are configurable templates.

## Endpoint proposals

All requests are GET, include Accept: application/json, and authenticate with the
configured service bearer credential. Each response must be JSON, <=64 KiB, with
exact contract_version "0.1" and closed fields. Each template variable is a full
path segment, occurs once, and is percent-encoded as an opaque identifier.
Variables cannot occur in the origin or introduce query strings. No ambient
proxy discovery, redirect following, userinfo, query, or fragment is allowed.

| Port | Proposed endpoint template | Response |
|---|---|---|
| ClaimContextPort | /v1/repositories/{repository_id}/claims/{claim_id}/analysis-reference | Exact AdmittedClaimReference lookup projection. |
| RepositoryPolicyPort | /v1/repositories/{repository_id}/notification-policy | Exact RepositoryPolicy DTO. |
| MembershipPort | /v1/repositories/{repository_id}/workspaces/{workspace_id}/membership | contract_version, repository_id, workspace_id, is_member (boolean). |

Shared Context must authenticate/authorize the service caller and resolve only
verified, currently analysis-eligible admitted claims. Returning a projection is
the owner's assertion of that authority; the HTTP adapter cannot independently
re-verify a repository or infer claim lifecycle. A producer manifest must never
be served as an admitted reference. Registration resolves the workspace's actual
repository permission. Policy must be explicit; there is no fallback threshold.

## Failure semantics

- 200 plus valid correlated DTO: return the typed projection/policy/boolean.
- 404: return None (missing/unknown); membership 404 is never false.
- 401/403: service authentication/authorization unavailable, never an assertion
  that the recipient is not a member. Raise DependencyUnavailable.
- Network/socket timeout, non-2xx status, or upstream failure: DependencyUnavailable.
- Wrong version/shape/type, malformed/oversized JSON, non-200 success, wrong
  repository/artifact/workspace: ContractError, with no raw response copied to logs.
- Explicit membership denial requires a valid matching 200 is_member=false DTO.

Routing translates these into its existing explicit missing-dependency or
invalid-response decisions. During delivery, invalid membership responses are
recorded as delivery.invalid_dependency and retried without sending Notification.
Unexpected programming exceptions remain visible; no error grants permission.

Membership is fetched again before each delivery attempt. No HTTP result cache
is provided. Repeating an already decided routing submission still returns its
original immutable decision under the existing idempotency contract.

## Runtime configuration

Development fixture mode is unchanged and requires --allow-test-adapters.
New integration/production configs have exactly: contract_version, mode,
database, upstreams, principals, notification, delivery_policy. upstreams has
exactly shared_context, policy, membership; each has endpoint_template, token_env,
timeout_seconds, allow_insecure_loopback. All values must be explicitly supplied.
HTTP Notification remains separately configured. Fixture keys or test-inbox
selection in these modes fail startup; --allow-test-adapters cannot override it.

Integration mode permits explicit loopback HTTP for local contract proofs only.
Production mode requires HTTPS for every dependency and rejects any insecure
opt-in, even if the supplied URL happens to be HTTPS. The CLI continues binding
to loopback; a production ingress/identity-provider deployment remains separate.
Health mode identifies integration vs production vs development; test_adapters
reports local composition only, not the authenticity of remote services.

Use build_runtime for mode selection. Existing build_development_runtime remains
an explicit fixture-only factory. No outbound request is made during startup and
no missing environment token is guessed. The worker does not need inbound API
credentials. The shared integration factory currently validates credentials for
all selected upstream adapters and Notification, including claim/policy adapters
that only routing uses.

The adapter's default upper response bound is 64 KiB. Configured timeout is a
positive finite socket-operation timeout (proposed 5s); it is not a total request
deadline for a trickling peer. Lookups are synchronous and new routing builds
hold SQLite's write transaction, so upstream services must keep latency bounded.
Async intake, total deadlines, and deployment tuning remain separate work.

## Assumptions and replacement points

| ID | Assumption | Replacement point |
|---|---|---|
| O-A24 | Owners expose GET endpoints for eligible claim projections, policy, membership. | Explicit endpoint templates and DTO adapters; agree with owners before real integration. |
| O-A25 | Membership uses correlated 200 boolean; 404 means unknown; 403 is a caller-auth failure. | Versioned service contract, never silently reinterpret status codes. |
| O-A26 | Independent environment credentials per upstream; TLS required outside explicit loopback integration. | Trusted service config/identity provider. |
| O-A27 | Closed 0.1 JSON, 64 KiB cap, configured socket timeout, no redirects/proxies/cache. | HTTP adapter and versioned service contract. |
| O-A28 | Integration/production composition requires every upstream and Notification over HTTP. | Runtime factory; future adapters must be selected explicitly. |
