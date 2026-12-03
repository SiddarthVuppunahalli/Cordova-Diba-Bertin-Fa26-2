# Connecting the Orchestrator to upstream services

HttpClaimContext, HttpRepositoryPolicies, and HttpMembership implement the existing
ports with real authenticated HTTP GET requests. They contain no local admission,
registration, or policy authority. A trusted service owner must supply the facts.

## Run the complete local contract proof

```powershell
python -m examples.orchestration_integration_demo
```

This starts an API plus **explicit local contract stubs with fabricated facts**.
The Orchestrator uses HTTP for every external port, resolves claim/policy/member
metadata, hands an alert to the durable Notification test inbox, rechecks a changed
membership before delivery, and fails closed when membership becomes unknown.
Temporary credentials are not printed; all servers stop at the end. No external
services are contacted and no real notifications are sent.

The health mode is integration, not production. Its test_adapters flag identifies
local Python adapter selection only; it cannot prove remote service authenticity.

## Configuration for teammate services

Copy `examples/fixtures/orchestration-integration.json` into your ignored local
configuration directory. All paths resolve relative to that config. Update its
database path and replace every `.example` host with an endpoint deliberately
provided by the relevant owner. Placeholder hosts are never contacted at startup.
The file names environment variables, never credential values.

| Dependency | Proposed path | Owner must provide |
|---|---|---|
| Shared Context | /v1/repositories/{repository_id}/claims/{claim_id}/analysis-reference | Verified, currently eligible AdmittedClaimReference with correct evidence scope. |
| Repository policy | /v1/repositories/{repository_id}/notification-policy | Explicit versioned threshold policy for that repository. |
| Registration/membership | /v1/repositories/{repository_id}/workspaces/{workspace_id}/membership | Correlated versioned is_member boolean. |
| Notification | Configured POST endpoint | Idempotent durable receipt matching the alert. |

These endpoint paths and exact DTOs are **provisional proposals**. Agree them with
the owners before real integration; change configured templates if paths differ.
Do not wrap a producer's claim in a lookup response as a substitute for admission.
Shared Context owns eligibility, provenance, visibility, and service authorization.

Required credential variable names in the template:

- INSYNC_INTEGRATION_API_TOKEN: inbound API service credential.
- INSYNC_SHARED_CONTEXT_TOKEN: Shared Context lookup credential.
- INSYNC_POLICY_TOKEN: repository policy lookup credential.
- INSYNC_MEMBERSHIP_TOKEN: registration lookup credential.
- INSYNC_NOTIFICATION_TOKEN: Notification handoff credential.

Populate them in your local environment through your chosen secret mechanism.
Values require at least 32 printable non-whitespace ASCII characters. Serve uses
the inbound API principal grants; the worker does not need that inbound token.
The shared runtime factory currently validates all selected outbound credentials
for either command, including claim/policy ports the worker does not call.

Start the API after configuring actual trusted endpoints and credentials:

```powershell
python -m insync.orchestration.app serve --config .agent-local/orchestration/integration.json
```

Run its worker against the same file-backed database:

```powershell
python -m insync.orchestration.app worker --config .agent-local/orchestration/integration.json --once
```

Omit --once for continuous polling. Both commands retain the existing authenticated
API, actor receipts, idempotent retries, delivery leases, and audit behavior.

## Mode separation

| Mode | Upstreams | Notification | Fixture opt-in |
|---|---|---|---|
| development | Explicit local fixtures | Test inbox or HTTP | --allow-test-adapters required for fixtures. |
| integration | All three HTTP adapters | HTTP only | Fixture keys and test overrides refused. Explicit loopback HTTP may be configured. |
| production | All three HTTPS adapters | HTTPS only | Fixtures and insecure overrides refused. |

Use build_runtime for mode selection; build_development_runtime remains a
fixture-only compatibility entry point. The CLI binds loopback in every mode;
production ingress and identity-provider deployment remain separate work.

## Failure behavior

- Missing claim/policy/membership (404): unknown, never fabricated success.
- Service 401/403, network failure, timeout, non-2xx response: dependency unavailable.
- Valid 200 membership false: explicit recipient denial.
- Wrong DTO version, extra/raw-source fields, mismatched IDs, malformed JSON,
  unsupported success status, or oversized response: explicit contract failure.
- During delivery, malformed membership retries as delivery.invalid_dependency;
  denied membership blocks without contacting Notification.

Requests percent-encode identifiers into full path segments, refuse redirects and
ambient proxies, and do not cache membership. Service responses and credentials
are never copied into errors/audits. An immutable routing retry does not repeat
lookups; revised evidence must use new producer submission keys.

Lookups use a configurable socket timeout and 64 KiB response cap. They are
synchronous and routing currently holds a SQLite write transaction during new
lookups. Total request deadlines, higher-throughput intake, and production tuning
remain hardening work. No deployment topology or neighboring implementation has
been silently chosen.

Exact semantics and O-A24..O-A28 are in
[`orchestration-upstreams.md`](../../agent/contracts/orchestration-upstreams.md).
