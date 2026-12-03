from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from insync.contracts.delivery import DeliveryPolicy, NotificationReceipt
from insync.contracts.routing import AdmittedClaimReference, RepositoryPolicy, RoutingDecision, to_dict
from insync.orchestration import Orchestrator
from insync.orchestration.delivery import DeliveryWorker
from insync.orchestration.ports import DependencyUnavailable
from insync.orchestration.sqlite_store import SqliteRoutingStore
from insync.orchestration.testing import FakeClaimContext, FakeMembership, FakeRepositoryPolicies
from insync.orchestration.testing_delivery import SqliteTestNotificationInbox


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.now = datetime(2026, 12, 3, tzinfo=timezone.utc)
        self.clock = lambda: self.now
        fixture = Path(__file__).resolve().parents[1] / "examples/fixtures/routing-request.json"
        self.payload = json.loads(fixture.read_text())
        self.claims = FakeClaimContext((AdmittedClaimReference(
            "0.1", "repository-demo", "claim-demo-1", "workspace-producer",
            "manifest-demo-1", "verification-demo-1", "local", ("evidence-demo-1",)),))
        self.policies = FakeRepositoryPolicies((RepositoryPolicy(
            "0.1", "policy-demo", "revision-1", "repository-demo", 70),))
        self.members = FakeMembership((("repository-demo", "workspace-consumer"),))
        self.store = SqliteRoutingStore(self.root / "routing.sqlite")
        self.inbox = SqliteTestNotificationInbox(self.root / "notification.sqlite", clock=self.clock)
        self.core = self.make_core(self.store)
        self.worker = DeliveryWorker(self.store, self.inbox, self.members, clock=self.clock)

    def make_core(self, store):
        return Orchestrator(self.claims, self.policies, self.members, store, clock=self.clock)

    def route(self):
        result = self.core.route(self.payload)
        self.assertEqual("alerts_created", result.status)
        return result, result.alerts[0].alert_id

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)

    def test_decision_and_outbox_survive_reopen_and_original_retry(self):
        first, alert_id = self.route()
        reopened = SqliteRoutingStore(self.store.path)
        self.claims.claims.clear()  # A retry must not rebuild against changed dependencies.
        self.assertEqual(first, self.make_core(reopened).route(self.payload))
        self.assertEqual((first,), reopened.decisions)
        self.assertEqual("pending", reopened.get_delivery(alert_id).status)
        self.assertEqual(1, len(reopened.list_deliveries()))

    def test_changed_retry_after_restart_is_audited_without_duplicate_outbox(self):
        first, _ = self.route()
        self.payload["risk_assessment"]["score"] = 50
        result = self.make_core(SqliteRoutingStore(self.store.path)).route(self.payload)
        self.assertEqual("submission.idempotency_conflict", result.reason_code)
        self.assertEqual(first, self.store.decisions[0])
        self.assertEqual(2, len(self.store.decisions))
        self.assertEqual(1, len(self.store.list_deliveries()))

    def test_unkeyed_rejection_is_durable_and_does_not_enqueue(self):
        self.payload["raw_source"] = "must not be persisted"
        result = self.core.route(self.payload)
        reopened = SqliteRoutingStore(self.store.path)
        self.assertEqual((result,), reopened.decisions)
        self.assertEqual((), reopened.list_deliveries())
        self.assertNotIn("must not be persisted", json.dumps(to_dict(reopened.decisions[0])))

    def test_no_alert_outcome_enqueues_nothing(self):
        self.payload["risk_assessment"]["score"] = 50
        result = self.core.route(self.payload)
        self.assertEqual("context_only", result.status)
        self.assertEqual((), self.store.list_deliveries())
        self.assertEqual((result,), SqliteRoutingStore(self.store.path).decisions)

    def test_partial_enqueue_failure_rolls_back_decision_and_submission(self):
        # Obtain a valid decision in another store, then make its second alert
        # collide at the SQL boundary after the first INSERT has succeeded.
        from insync.orchestration.testing import InMemoryRoutingStore
        result = self.make_core(InMemoryRoutingStore()).route(self.payload)
        malformed = replace(result, alerts=(result.alerts[0], replace(
            result.alerts[0], recipient_workspace_id="another-workspace", idempotency_key="second-key")))
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.execute_once("repository-demo", "finding-key", "risk-key", result.input_digest,
                                    lambda: malformed)
        self.assertEqual((), self.store.decisions)
        self.assertEqual((), self.store.list_deliveries())
        recovered = self.store.execute_once("repository-demo", "finding-key", "risk-key", result.input_digest,
                                           lambda: result)
        self.assertEqual(result, recovered)

    def test_abrupt_process_exit_before_commit_leaves_no_partial_decision(self):
        script = r'''
import json, os, sqlite3, sys
from pathlib import Path
from insync.orchestration.sqlite_store import SqliteRoutingStore
from insync.orchestration import Orchestrator
from insync.orchestration.testing import FakeClaimContext, FakeMembership, FakeRepositoryPolicies
from insync.contracts.routing import AdmittedClaimReference, RepositoryPolicy
class CrashingStore(SqliteRoutingStore):
    def _connect(self):
        connection = super()._connect()
        connection.create_function("exit_before_commit", 0, lambda: os._exit(23))
        return connection
store = CrashingStore(sys.argv[1])
connection = store._connect()
connection.execute("CREATE TRIGGER crash_outbox BEFORE INSERT ON outbox BEGIN SELECT exit_before_commit(); END")
connection.close()
payload = json.loads(Path(sys.argv[2]).read_text())
core = Orchestrator(
    FakeClaimContext((AdmittedClaimReference("0.1","repository-demo","claim-demo-1","workspace-producer",
        "manifest-demo-1","verification-demo-1","local",("evidence-demo-1",)),)),
    FakeRepositoryPolicies((RepositoryPolicy("0.1","policy-demo","revision-1","repository-demo",70),)),
    FakeMembership((("repository-demo","workspace-consumer"),)), store)
core.route(payload)
'''
        database = self.root / "crashed.sqlite"
        fixture = Path(__file__).resolve().parents[1] / "examples/fixtures/routing-request.json"
        completed = subprocess.run([sys.executable, "-c", script, str(database), str(fixture)],
                                   capture_output=True, text=True, timeout=20)
        self.assertEqual(23, completed.returncode, completed.stderr)
        reopened = SqliteRoutingStore(database)
        self.assertEqual((), reopened.decisions)
        self.assertEqual((), reopened.list_deliveries())

    def test_concurrent_routing_connections_produce_one_batch(self):
        stores = [SqliteRoutingStore(self.store.path) for _ in range(4)]
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda index: self.make_core(stores[index % 4]).route(
                deepcopy(self.payload)), range(16)))
        self.assertTrue(all(result == results[0] for result in results))
        self.assertEqual(1, len(self.store.decisions))
        self.assertEqual(1, len(self.store.list_deliveries()))

    def test_worker_commits_matching_durable_receipt(self):
        decision, alert_id = self.route()
        self.assertEqual(alert_id, self.worker.deliver_one())
        record = SqliteRoutingStore(self.store.path).get_delivery(alert_id)
        self.assertEqual("accepted", record.status)
        self.assertEqual(1, record.attempts)
        self.assertEqual(self.inbox.receipts[0], record.receipt)
        self.assertEqual(decision, self.store.decisions[0])
        self.assertIsNone(self.worker.deliver_one())

    def test_receipt_loss_after_consumer_commit_retries_without_duplicate_consumer_record(self):
        _, alert_id = self.route()
        inbox = self.inbox
        class LoseAck:
            def accept(self, alert):
                inbox.accept(alert)
                raise DependencyUnavailable("lost ACK")
        DeliveryWorker(self.store, LoseAck(), self.members, clock=self.clock).deliver_one()
        self.assertEqual(1, len(inbox.receipts))
        self.assertEqual("pending", self.store.get_delivery(alert_id).status)
        self.advance(5)
        reopened = SqliteRoutingStore(self.store.path)
        receiver = SqliteTestNotificationInbox(inbox.path, clock=self.clock)
        DeliveryWorker(reopened, receiver, self.members, clock=self.clock).deliver_one()
        self.assertEqual("accepted", reopened.get_delivery(alert_id).status)
        self.assertEqual(2, reopened.get_delivery(alert_id).attempts)
        self.assertEqual(1, len(receiver.receipts))

    def test_expired_lease_is_recovered_after_restart_and_stale_completion_is_fenced(self):
        _, alert_id = self.route()
        old = self.store.claim_next(self.now)
        original_receipt = self.inbox.accept(old.alert)
        self.advance(60)
        reopened = SqliteRoutingStore(self.store.path)
        new = reopened.claim_next(self.now)
        self.assertNotEqual(old.lease_token, new.lease_token)
        self.assertFalse(reopened.accept(old, original_receipt, self.now))
        self.assertFalse(reopened.fail(old, "delivery.adapter_error", self.now))
        repeated_receipt = self.inbox.accept(new.alert)
        self.assertEqual(original_receipt, repeated_receipt)
        self.assertTrue(reopened.accept(new, repeated_receipt, self.now))
        self.assertEqual("accepted", reopened.get_delivery(alert_id).status)
        self.assertEqual("delivery.lease_expired", reopened.list_attempts(alert_id)[0]["reason"])

    def test_concurrent_workers_cannot_hold_two_current_leases(self):
        _, alert_id = self.route()
        stores = [SqliteRoutingStore(self.store.path) for _ in range(8)]
        with ThreadPoolExecutor(max_workers=8) as pool:
            leases = list(pool.map(lambda store: store.claim_next(self.now), stores))
        self.assertEqual(1, sum(lease is not None for lease in leases))
        self.assertEqual(1, self.store.get_delivery(alert_id).attempts)

    def test_receipt_must_match_persisted_scope_not_only_supplied_lease(self):
        _, alert_id = self.route()
        lease = self.store.claim_next(self.now)
        forged = replace(lease, alert=replace(lease.alert, repository_id="another-repository"))
        forged_receipt = NotificationReceipt(
            "0.1", "receipt-for-wrong-scope", "another-repository", alert_id,
            lease.alert.idempotency_key, "2026-12-03T00:00:00Z", True)
        with self.assertRaises(ValueError):
            self.store.accept(forged, forged_receipt, self.now)
        self.assertEqual("in_flight", self.store.get_delivery(alert_id).status)
        self.assertIsNone(self.store.get_delivery(alert_id).receipt)

    def test_bounded_exponential_retry_and_audited_operator_recovery(self):
        policy = DeliveryPolicy(max_attempts=3, base_delay_seconds=2,
                                max_delay_seconds=3, lease_seconds=10)
        self.store = SqliteRoutingStore(self.store.path, delivery_policy=policy)
        self.core = self.make_core(self.store)
        _, alert_id = self.route()
        class Offline:
            def accept(self, alert):
                raise DependencyUnavailable("private endpoint/token not to audit")
        worker = DeliveryWorker(self.store, Offline(), self.members, clock=self.clock)
        worker.deliver_one()
        self.assertIsNone(worker.deliver_one())
        self.advance(2)
        worker.deliver_one()
        self.assertIsNone(worker.deliver_one())
        self.advance(3)
        worker.deliver_one()
        self.assertEqual("failed", self.store.get_delivery(alert_id).status)
        self.assertIsNone(worker.deliver_one())
        self.assertEqual(3, len(self.store.list_attempts(alert_id)))
        self.assertNotIn("private endpoint", json.dumps(self.store.list_attempts(alert_id)))
        self.store.retry_failed(alert_id, reason="Consumer recovered", additional_attempts=1, now=self.now)
        self.worker = DeliveryWorker(self.store, self.inbox, self.members, clock=self.clock)
        self.worker.deliver_one()
        self.assertEqual("accepted", self.store.get_delivery(alert_id).status)
        self.assertEqual(4, self.store.get_delivery(alert_id).attempts)
        self.assertEqual("Consumer recovered", self.store.list_operator_actions(alert_id)[0]["reason"])

    def test_persisted_policy_is_not_reset_on_reopen(self):
        policy = DeliveryPolicy(max_attempts=1)
        self.store = SqliteRoutingStore(self.store.path, delivery_policy=policy)
        self.core = self.make_core(self.store)
        _, alert_id = self.route()
        reopened = SqliteRoutingStore(self.store.path, delivery_policy=DeliveryPolicy(max_attempts=9))
        lease = reopened.claim_next(self.now)
        reopened.fail(lease, "delivery.dependency_unavailable", self.now)
        self.assertEqual("failed", reopened.get_delivery(alert_id).status)
        self.assertEqual(1, reopened.get_delivery(alert_id).max_attempts)

    def test_exhausted_crashed_lease_is_visible_failure(self):
        self.store = SqliteRoutingStore(self.store.path, delivery_policy=DeliveryPolicy(max_attempts=1))
        self.core = self.make_core(self.store)
        _, alert_id = self.route()
        self.store.claim_next(self.now)
        self.advance(60)
        self.assertIsNone(self.store.claim_next(self.now))
        record = self.store.get_delivery(alert_id)
        self.assertEqual("failed", record.status)
        self.assertEqual("delivery.lease_expired", record.last_reason)

    def test_revoked_membership_blocks_without_sending_and_can_be_recovered(self):
        _, alert_id = self.route()
        self.members.memberships.clear()
        self.worker.deliver_one()
        self.assertEqual("blocked", self.store.get_delivery(alert_id).status)
        self.assertEqual((), self.inbox.receipts)
        self.members.memberships.add(("repository-demo", "workspace-consumer"))
        self.store.retry_failed(alert_id, reason="Membership restored", now=self.now)
        self.assertEqual(6, self.store.get_delivery(alert_id).max_attempts)
        self.worker.deliver_one()
        self.assertEqual("accepted", self.store.get_delivery(alert_id).status)

    def test_store_failure_is_not_reclassified_as_notification_adapter_failure(self):
        _, alert_id = self.route()
        self.members.memberships.clear()
        calls = []
        def broken_write(*args, **kwargs):
            calls.append((args, kwargs))
            raise sqlite3.OperationalError("simulated unavailable storage")
        self.store.fail = broken_write
        with self.assertRaises(sqlite3.OperationalError):
            self.worker.deliver_one()
        self.assertEqual(1, len(calls))
        self.assertEqual("delivery.recipient_denied", calls[0][0][1])
        self.assertEqual("in_flight", self.store.get_delivery(alert_id).status)
        self.assertEqual((), self.inbox.receipts)

    def test_unknown_membership_retries_without_sending(self):
        _, alert_id = self.route()
        self.members.is_repository_member = lambda *_: None
        self.worker.deliver_one()
        self.assertEqual("pending", self.store.get_delivery(alert_id).status)
        self.assertEqual((), self.inbox.receipts)

    def test_mismatched_or_non_durable_receipt_never_accepts(self):
        _, alert_id = self.route()
        inbox = self.inbox
        class WrongReceipt:
            def accept(self, alert):
                return replace(inbox.accept(alert), alert_id="different-alert")
        worker = DeliveryWorker(self.store, WrongReceipt(), self.members, clock=self.clock)
        worker.deliver_one()
        self.assertEqual("delivery.invalid_receipt", self.store.get_delivery(alert_id).last_reason)
        self.advance(5)
        class EphemeralReceipt:
            def accept(self, alert):
                return replace(inbox.accept(alert), durable=False)
        DeliveryWorker(self.store, EphemeralReceipt(), self.members, clock=self.clock).deliver_one()
        self.assertEqual("pending", self.store.get_delivery(alert_id).status)

    def test_malformed_receipt_is_audited_instead_of_throwing(self):
        _, alert_id = self.route()
        inbox = self.inbox
        class Malformed:
            def accept(self, alert):
                return replace(inbox.accept(alert), receipt_id=object())
        DeliveryWorker(self.store, Malformed(), self.members, clock=self.clock).deliver_one()
        self.assertEqual("delivery.invalid_receipt", self.store.get_delivery(alert_id).last_reason)

    def test_unexpected_adapter_bug_is_recorded_and_propagates(self):
        _, alert_id = self.route()
        class Bug:
            def accept(self, alert):
                raise RuntimeError("private provider response")
        with self.assertRaises(RuntimeError):
            DeliveryWorker(self.store, Bug(), self.members, clock=self.clock).deliver_one()
        self.assertEqual("delivery.adapter_error", self.store.get_delivery(alert_id).last_reason)
        self.assertNotIn("private provider", json.dumps(self.store.list_attempts(alert_id)))

    def test_inbox_conflicting_key_does_not_replace_original_receipt(self):
        decision, _ = self.route()
        receipt = self.inbox.accept(decision.alerts[0])
        with self.assertRaises(ValueError):
            self.inbox.accept(replace(decision.alerts[0], summary="different content"))
        self.assertEqual((receipt,), self.inbox.receipts)

    def test_accepted_item_cannot_be_requeued_by_operator(self):
        _, alert_id = self.route()
        self.worker.deliver_one()
        with self.assertRaises(ValueError):
            self.store.retry_failed(alert_id, reason="Should be refused", now=self.now)
        self.assertEqual((), self.store.list_operator_actions(alert_id))

    def test_invalid_policy_and_unsupported_schema_fail_explicitly(self):
        for values in ({"max_attempts": True}, {"max_attempts": 0},
                       {"lease_seconds": -1}, {"base_delay_seconds": 500}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                DeliveryPolicy(**values)
        with self.assertRaises(ValueError):
            SqliteRoutingStore(":memory:")
        connection = sqlite3.connect(str(self.root / "unsupported.sqlite"))
        connection.execute("PRAGMA user_version=99")
        connection.close()
        with self.assertRaises(RuntimeError):
            SqliteRoutingStore(self.root / "unsupported.sqlite")

    def test_persisted_wire_round_trip_and_sqlite_settings(self):
        result, _ = self.route()
        self.assertEqual(result, RoutingDecision.from_dict(to_dict(result)))
        connection = self.store._connect()
        try:
            self.assertEqual("wal", connection.execute("PRAGMA journal_mode").fetchone()[0])
            self.assertEqual(2, connection.execute("PRAGMA synchronous").fetchone()[0])
            self.assertEqual(1, connection.execute("PRAGMA foreign_keys").fetchone()[0])
        finally:
            connection.close()


if __name__ == "__main__":
    unittest.main()
