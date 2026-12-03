"""Local SQLite recovery demo. Fabricated upstream metadata; no messages sent."""

import argparse
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from insync.contracts.delivery import DeliveryPolicy
from insync.contracts.routing import AdmittedClaimReference, RepositoryPolicy
from insync.orchestration import Orchestrator
from insync.orchestration.delivery import DeliveryWorker
from insync.orchestration.ports import DependencyUnavailable
from insync.orchestration.sqlite_store import SqliteRoutingStore
from insync.orchestration.testing import FakeClaimContext, FakeMembership, FakeRepositoryPolicies
from insync.orchestration.testing_delivery import SqliteTestNotificationInbox


def demonstrate(directory):
    print("InSync durable handoff demo: FABRICATED METADATA / TEST NOTIFICATION INBOX")
    print("No external messages are sent. Time advances explicitly; there are no waits.\n")
    now = [datetime(2026, 12, 3, tzinfo=timezone.utc)]
    clock = lambda: now[0]
    policy = DeliveryPolicy(max_attempts=2, base_delay_seconds=2,
                            max_delay_seconds=8, lease_seconds=10)
    store = SqliteRoutingStore(directory / "routing.sqlite", delivery_policy=policy)
    inbox = SqliteTestNotificationInbox(directory / "notification-test-inbox.sqlite", clock=clock)
    claims = FakeClaimContext((AdmittedClaimReference(
        "0.1", "repository-demo", "claim-demo-1", "workspace-producer",
        "manifest-demo-1", "verification-demo-1", "local", ("evidence-demo-1",)),))
    policies = FakeRepositoryPolicies((RepositoryPolicy(
        "0.1", "policy-demo", "revision-1", "repository-demo", 70),))
    membership = FakeMembership((("repository-demo", "workspace-consumer"),))
    payload = json.loads((Path(__file__).parent / "fixtures/routing-request.json").read_text())

    def core(storage):
        return Orchestrator(claims, policies, membership, storage, clock=clock)

    decision = core(store).route(payload)
    alert_id = decision.alerts[0].alert_id
    print(f"1. Atomic route + outbox commit: {store.get_delivery(alert_id).status}")
    store = SqliteRoutingStore(store.path, delivery_policy=policy)
    repeated = core(store).route(payload)
    assert repeated == decision
    print("2. Reopened database: duplicate returns the same decision and alert IDs")

    class OfflineNotification:
        def accept(self, alert):
            raise DependencyUnavailable("simulated offline receiver")

    DeliveryWorker(store, OfflineNotification(), membership, clock=clock).deliver_one()
    record = store.get_delivery(alert_id)
    assert record.status == "pending" and record.attempts == 1
    print(f"3. Transient outage: {record.status}, attempt {record.attempts}, retry scheduled")
    now[0] += timedelta(seconds=2)

    class LoseReceipt:
        def accept(self, alert):
            inbox.accept(alert)  # The independent consumer transaction commits.
            raise DependencyUnavailable("simulated receipt loss after consumer commit")

    DeliveryWorker(store, LoseReceipt(), membership, clock=clock).deliver_one()
    assert store.get_delivery(alert_id).status == "failed" and len(inbox.receipts) == 1
    print("4. Consumer committed, receipt lost: exhausted delivery remains visibly failed")
    store = SqliteRoutingStore(store.path, delivery_policy=policy)
    inbox = SqliteTestNotificationInbox(inbox.path, clock=clock)
    store.retry_failed(alert_id, reason="Receiver recovered after lost receipt", now=clock())
    DeliveryWorker(store, inbox, membership, clock=clock).deliver_one()
    assert store.get_delivery(alert_id).status == "accepted" and len(inbox.receipts) == 1
    print("5. Audited operator retry: accepted; consumer still has exactly one receipt")

    candidate = deepcopy(payload)
    candidate["finding"]["idempotency_key"] = "demo-crashed-worker-finding"
    candidate["risk_assessment"]["idempotency_key"] = "demo-crashed-worker-risk"
    crashed = core(store).route(candidate).alerts[0]
    old_lease = store.claim_next(clock())
    receipt = inbox.accept(old_lease.alert)
    # Simulate a worker disappearing before it can finalize the outbox.
    now[0] += timedelta(seconds=10)
    store = SqliteRoutingStore(store.path, delivery_policy=policy)
    DeliveryWorker(store, inbox, membership, clock=clock).deliver_one()
    assert store.get_delivery(crashed.alert_id).status == "accepted"
    assert store.accept(old_lease, receipt, clock()) is False
    assert len(inbox.receipts) == 2
    print("6. Crashed worker: expired lease recovered, stale completion fenced, consumer deduplicated")

    candidate["finding"]["idempotency_key"] = "demo-revoked-workspace-finding"
    candidate["risk_assessment"]["idempotency_key"] = "demo-revoked-workspace-risk"
    revoked = core(store).route(candidate).alerts[0]
    membership.memberships.clear()
    DeliveryWorker(store, inbox, membership, clock=clock).deliver_one()
    assert store.get_delivery(revoked.alert_id).status == "blocked" and len(inbox.receipts) == 2
    print("7. Permission revoked before handoff: blocked; no consumer call")

    print("\nFinal persisted delivery states:")
    for record in store.list_deliveries():
        print(f"  {record.status}: {record.attempts} attempt(s), {record.last_reason}")
    print(f"\nRouting database: {store.path}")
    print(f"Test inbox: {inbox.path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path,
                        help="Keep databases in a NEW directory; default is a temporary demo.")
    options = parser.parse_args()
    if options.directory is not None:
        if options.directory.exists():
            parser.error("--directory must name a new directory so existing data is preserved")
        options.directory.mkdir(parents=True)
        demonstrate(options.directory)
    else:
        with TemporaryDirectory(prefix="insync-delivery-demo-") as temporary:
            demonstrate(Path(temporary))
            print("\nTemporary demo files will be removed. Use --directory to keep a run.")


if __name__ == "__main__":
    main()
