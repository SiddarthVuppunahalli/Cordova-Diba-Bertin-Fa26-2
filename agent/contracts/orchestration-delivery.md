# Orchestration durable delivery - provisional 0.1

Under DEC-015, add local durable persistence and at-least-once alert handoff
without changing the routing 0.1 payload. Python types are in
`insync/contracts/delivery.py`; ports remain framework-independent.

## Transaction and receipt boundary

SqliteRoutingStore commits submission identity, input digest, immutable decision,
and every created alert's outbox entry in one transaction before route returns.
It also commits unkeyed rejection audits. A local committed result is not a
statement that Notification received anything. Failed builds or writes roll back
the entire result. The adapter accepts file-backed databases only, enables WAL,
foreign keys, a bounded busy timeout, and synchronous FULL. Schema versions fail
explicitly when unsupported. SQLite is for local deployment on a local filesystem;
there is no distributed transaction or network-filesystem guarantee.

## Outbox state and work ownership

States: `pending`, `in_flight`, `accepted`, `failed`, `blocked`.

- Claim a due item in a short atomic transaction, increment its attempt count,
  record the attempt, and assign an unguessable lease token and expiry.
- Calls to Notification happen outside database transactions.
- Only the current, unexpired lease token may complete or reschedule an item.
  A stale worker cannot overwrite a newer result.
- Expired leases finish as `delivery.lease_expired`; exhausted items become
  `failed`, otherwise they become immediately available for a new attempt.
- Recover expired leases whenever a worker polls, including after restart.
- At most one current lease exists, but slow/crashed workers may have reached a
  receiver before losing the ACK. Notification must durably deduplicate stable
  (repository_id, alert.idempotency_key) and reject changed content under that key.

DeliveryStore exposes claim_next, accept, fail, retry_failed, get_delivery,
list_deliveries, and list_attempts. Every attempt retains token/alert reference,
attempt number, rule/version, start/end times, outcome, and machine-readable
reason. Retried operator actions also retain a bounded reason, time, and rule.
No adapter exception text, source, or secret response body is copied into audits.

## NotificationPort and receipt

`NotificationPort.accept(alert: Alert) -> NotificationReceipt` operates through a
trusted configured adapter. A receipt has exactly:

| Field | Meaning |
|---|---|
| contract_version | Exactly `0.1`. |
| receipt_id | Consumer-generated stable receipt identifier. |
| repository_id | Must match the submitted alert. |
| alert_id | Must match the submitted alert. |
| idempotency_key | Must match the submitted alert key. |
| accepted_at | A UTC ISO timestamp of durable acceptance. |
| durable | Must be the boolean true; an ephemeral ACK is insufficient. |

The worker validates the DTO and correlation before marking accepted. Receipt
claims are meaningful only from an authenticated, trusted Notification adapter;
this is not permission to trust arbitrary caller-supplied durable flags. Repeated
acceptance returns the original receipt. Acceptance is not channel delivery,
human acknowledgement, or an AlertOutcome; those remain Notification's contract.

Before every send, resolve current repository membership. Denied access becomes
`blocked` without calling Notification. Unknown membership or a declared outage
retries. A malformed/non-durable/mismatched receipt retries without accepting.
Unexpected adapter exceptions are audited/rescheduled with a generic code and
then propagate so programming defects are visible.

## Retry policy and operator recovery

Each new outbox item persists its DeliveryPolicy: max_attempts=5,
base_delay_seconds=5, max_delay_seconds=300, lease_seconds=60. Attempts include
crashed/expired leases. After failed attempt n, wait
min(max_delay, base_delay * 2**(n-1)). No jitter is used for deterministic local
proof. Parameters must be positive integers (no booleans), max_attempts <=1000,
base_delay <= max_delay. Policy changes affect new items, preserving existing
budgets across restart.

On exhaustion retain `failed` and the last reason; never silently discard.
retry_failed is an explicit operator action allowed for failed/blocked items,
requires a reason and positive additional attempt budget, and records the action
before requeueing. It never rewrites the original routing decision or prior
attempts. Operator authentication belongs in the future application/API boundary.

## Provisional assumptions

| ID | Assumption | Replacement point |
|---|---|---|
| O-A12 | File-backed SQLite is the local durable adapter. | Implement the same store ports over PostgreSQL for integration. |
| O-A13 | Five attempts, 5s base, 300s cap, 60s lease. | DeliveryPolicy for newly queued items. |
| O-A14 | Receipt means durable consumer acceptance only. | Real trusted Notification adapter and receipt contract agreement. |
| O-A15 | Fenced expiring leases, with receiver dedupe required. | Worker/storage adapter; never assume exactly-once transport. |
| O-A16 | Membership is checked again per attempt. | Membership/Notification authorization adapters. |
| O-A17 | Failed/blocked items need audited manual retry. | Operator-facing authenticated application boundary. |

The SQLite test inbox is explicitly test-only. It simulates a durable idempotent
consumer, sends no messages, and does not implement production Notification.
