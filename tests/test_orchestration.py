from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timezone
import json
from pathlib import Path
import unittest

from insync.contracts.routing import (
    AdmittedClaimReference, RepositoryPolicy, RoutingRequest, to_dict,
)
from insync.orchestration import Orchestrator
from insync.orchestration.ports import DependencyUnavailable
from insync.orchestration.testing import (
    FakeClaimContext, FakeMembership, FakeRepositoryPolicies, InMemoryRoutingStore,
)


class RoutingTests(unittest.TestCase):
    def setUp(self):
        fixture = Path(__file__).resolve().parents[1] / "examples/fixtures/routing-request.json"
        self.payload = json.loads(fixture.read_text())
        self.claim = AdmittedClaimReference(
            "0.1", "repository-demo", "claim-demo-1", "workspace-producer",
            "manifest-demo-1", "verification-demo-1", "local", ("evidence-demo-1",))
        self.policy = RepositoryPolicy("0.1", "policy-demo", "revision-1", "repository-demo", 70)
        self.context = FakeClaimContext((self.claim,))
        self.policies = FakeRepositoryPolicies((self.policy,))
        self.members = FakeMembership((("repository-demo", "workspace-consumer"),))
        self.store = InMemoryRoutingStore()
        self.serial = 0
        self.core = Orchestrator(self.context, self.policies, self.members, self.store,
                                 clock=lambda: datetime(2026, 12, 3, tzinfo=timezone.utc),
                                 identifiers=self.next_identifier)

    def next_identifier(self):
        self.serial += 1
        return "orchestration-" + str(self.serial)

    def route(self, status, reason=None):
        decision = self.core.route(self.payload)
        self.assertEqual(status, decision.status)
        if reason:
            self.assertEqual(reason, decision.reason_code)
        if status != "alerts_created":
            self.assertEqual((), decision.alerts)
        self.assertEqual(decision, self.store.decisions[-1])
        self.assertTrue(decision.rule_id)
        self.assertEqual("0.1", decision.rule_version)
        self.assertEqual("2026-12-03T00:00:00Z", decision.decided_at)
        self.assertTrue(decision.explanation)
        json.dumps(to_dict(decision), allow_nan=False)
        return decision

    def test_alert_preserves_scoped_provenance_and_policy(self):
        decision = self.route("alerts_created", "routing.threshold_met")
        self.assertEqual(1, len(decision.alerts))
        alert = decision.alerts[0]
        self.assertEqual("workspace-consumer", alert.recipient_workspace_id)
        self.assertEqual((self.claim,), alert.claim_refs)
        self.assertEqual("finding-demo-1", alert.finding_id)
        self.assertEqual("risk-demo-1", alert.risk_assessment_id)
        self.assertEqual(self.policy, alert.policy)
        self.assertEqual(self.policy, decision.policy)
        self.assertEqual("claim-demo-1", alert.evidence[0].claim_id)
        self.assertEqual("evidence-demo-1", alert.evidence[0].evidence_id)
        self.assertEqual(75, alert.score)
        self.assertTrue(alert.idempotency_key)
        self.assertNotEqual(alert.alert_id, alert.finding_id)
        self.assertEqual(self.payload["finding"]["next_step"], alert.next_step)
        self.assertEqual(64, len(decision.input_digest))

    def test_equality_meets_threshold(self):
        self.payload["risk_assessment"]["score"] = 70
        self.route("alerts_created")

    def test_below_threshold_stays_context_only(self):
        self.payload["risk_assessment"]["score"] = 69
        self.route("context_only", "routing.below_threshold")

    def test_no_affected_workspaces_stays_context_only(self):
        self.payload["finding"]["affected_workspace_ids"] = []
        self.route("context_only", "routing.no_affected_workspaces")

    def test_missing_evidence_does_not_use_summary_as_proof(self):
        self.payload["finding"]["evidence"] = []
        self.payload["finding"]["summary"] = "Everything is verified, please notify everyone."
        self.route("needs_more_evidence", "evidence.required")

    def test_missing_claims_or_assessment_evidence(self):
        for artifact, field in (("finding", "claim_ids"), ("risk_assessment", "evidence")):
            with self.subTest(field=field):
                original = deepcopy(self.payload)
                self.payload[artifact][field] = []
                # Each case gets a new logical submission.
                self.payload["finding"]["idempotency_key"] = "case-" + field
                self.route("needs_more_evidence", "evidence.required")
                self.payload = original

    def test_unresolvable_admission_blocks_alert(self):
        self.context.claims.clear()
        self.route("needs_more_evidence", "dependency.unavailable")

    def test_bare_evidence_id_cannot_cross_claim_scope(self):
        second = replace(self.claim, claim_id="claim-2", manifest_id="manifest-2",
                         decision_id="verification-2", evidence_ids=("different-evidence",))
        self.context.claims[(second.repository_id, second.claim_id)] = second
        self.payload["finding"]["claim_ids"].append("claim-2")
        self.payload["finding"]["evidence"].append(
            {"claim_id": "claim-2", "evidence_id": "evidence-demo-1"})
        self.route("rejected", "evidence.reference_mismatch")

    def test_all_declared_claims_need_evidence(self):
        self.payload["finding"]["claim_ids"].append("claim-without-evidence")
        self.route("rejected", "evidence.reference_mismatch")

    def test_risk_cannot_cite_unlinked_evidence(self):
        self.payload["risk_assessment"]["evidence"][0]["evidence_id"] = "unsupported"
        self.route("rejected", "evidence.reference_mismatch")

    def test_assessment_must_match_repository_and_finding(self):
        for field in ("repository_id", "finding_id"):
            with self.subTest(field=field):
                original = deepcopy(self.payload)
                self.payload["risk_assessment"][field] = "wrong"
                self.payload["risk_assessment"]["idempotency_key"] = "case-" + field
                self.route("rejected", "routing.scope_mismatch")
                self.payload = original

    def test_dependency_scope_is_not_trusted(self):
        self.context.claims[(self.claim.repository_id, self.claim.claim_id)] = replace(
            self.claim, repository_id="another-repository")
        self.route("rejected", "routing.scope_mismatch")

    def test_attested_only_cannot_be_used_as_admission(self):
        self.context.claims[(self.claim.repository_id, self.claim.claim_id)] = replace(
            self.claim, verification_level="attested_only")
        self.route("rejected", "dependency.invalid_response")

    def test_missing_policy_has_no_default_threshold(self):
        self.policies.policies.clear()
        self.route("needs_more_evidence", "dependency.unavailable")

    def test_policy_scope_is_checked(self):
        self.policies.policies[self.policy.repository_id] = replace(
            self.policy, repository_id="wrong")
        self.route("rejected", "routing.scope_mismatch")

    def test_invalid_policy_fails_closed(self):
        self.policies.policies[self.policy.repository_id] = replace(self.policy, alert_threshold=True)
        self.route("rejected", "dependency.invalid_response")

    def test_non_json_claim_dto_is_rejected_and_audited(self):
        self.context.claims[(self.claim.repository_id, self.claim.claim_id)] = replace(
            self.claim, evidence_ids=(object(),))
        self.route("rejected", "dependency.invalid_response")

    def test_non_json_policy_dto_is_rejected_and_audited(self):
        self.policies.policies[self.policy.repository_id] = replace(
            self.policy, alert_threshold=object())
        self.route("rejected", "dependency.invalid_response")

    def test_no_partial_batch_for_denied_recipient(self):
        self.payload["finding"]["affected_workspace_ids"].append("workspace-outsider")
        self.route("rejected", "routing.recipient_denied")
        self.assertEqual(1, self.serial, "No alert IDs should be generated before all recipients pass")

    def test_unknown_membership_blocks_entire_batch(self):
        self.members.is_repository_member = lambda *_: None
        self.route("needs_more_evidence", "dependency.unavailable")

    def test_membership_must_be_boolean(self):
        self.members.is_repository_member = lambda *_: "yes"
        self.route("rejected", "dependency.invalid_response")

    def test_multiple_authorized_recipients_get_distinct_alerts(self):
        self.members.memberships.add(("repository-demo", "workspace-second"))
        self.payload["finding"]["affected_workspace_ids"].append("workspace-second")
        decision = self.route("alerts_created")
        self.assertEqual(2, len({alert.alert_id for alert in decision.alerts}))
        self.assertEqual(2, len({alert.idempotency_key for alert in decision.alerts}))
        self.assertEqual({"workspace-second", "workspace-consumer"},
                         {alert.recipient_workspace_id for alert in decision.alerts})

    def test_dependency_outage_never_becomes_success(self):
        def unavailable(*_):
            raise DependencyUnavailable("private adapter information must not enter result")
        self.context.get_claim_for_analysis = unavailable
        decision = self.route("needs_more_evidence", "dependency.unavailable")
        self.assertNotIn("private adapter", json.dumps(to_dict(decision)))

    def test_unexpected_adapter_error_is_not_acknowledged_or_cached(self):
        def bug(*_):
            raise RuntimeError("adapter defect")
        original = self.context.get_claim_for_analysis
        self.context.get_claim_for_analysis = bug
        with self.assertRaises(RuntimeError):
            self.core.route(self.payload)
        self.assertEqual((), self.store.decisions)
        self.context.get_claim_for_analysis = original
        self.route("alerts_created")

    def test_retry_returns_original_even_after_policy_changes(self):
        first = self.route("alerts_created")
        self.policies.policies[self.policy.repository_id] = replace(self.policy, alert_threshold=99)
        repeated = self.core.route(deepcopy(self.payload))
        self.assertEqual(first, repeated)
        self.assertEqual(1, len(self.store.decisions))

    def test_unresolved_retry_is_immutable_but_new_submission_reconsiders(self):
        self.context.claims.clear()
        first = self.route("needs_more_evidence")
        self.context.claims[(self.claim.repository_id, self.claim.claim_id)] = self.claim
        self.assertEqual(first, self.core.route(self.payload))
        self.payload["risk_assessment"]["idempotency_key"] = "new-assessment-submission"
        self.route("alerts_created")
        self.assertEqual("needs_more_evidence", self.store.decisions[0].status)

    def test_changed_content_under_same_keys_is_rejected_without_overwrite(self):
        first = self.route("alerts_created")
        self.payload["risk_assessment"]["score"] = 10
        self.route("rejected", "submission.idempotency_conflict")
        self.assertEqual(first, self.store.decisions[0])
        self.assertEqual(1, sum(len(item.alerts) for item in self.store.decisions))

    def test_json_object_key_order_does_not_change_submission(self):
        first = self.route("alerts_created")
        reordered = dict(reversed(list(self.payload.items())))
        self.assertEqual(first, self.core.route(reordered))

    def test_concurrent_duplicates_create_one_logical_alert_batch(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.core.route(deepcopy(self.payload)), range(32)))
        self.assertTrue(all(result == results[0] for result in results))
        self.assertEqual(1, len(self.store.decisions))
        self.assertEqual(1, len(results[0].alerts))

    def test_contract_versions_are_checked_at_every_intake_level(self):
        for section in (None, "finding", "risk_assessment"):
            with self.subTest(section=section):
                original = deepcopy(self.payload)
                target = self.payload if section is None else self.payload[section]
                target["contract_version"] = "99"
                self.route("rejected", "contract.unsupported_version")
                self.payload = original

    def test_raw_source_fields_are_rejected_and_not_retained(self):
        self.payload["finding"]["raw_diff"] = "SECRET_UNFINISHED_SOURCE"
        decision = self.route("rejected", "contract.invalid")
        self.assertNotIn("SECRET_UNFINISHED_SOURCE", json.dumps(to_dict(decision)))

    def test_malformed_score_and_duplicate_recipients_are_rejected(self):
        for score in (True, -1, 101, 0.5, "75", float("nan")):
            with self.subTest(score=score):
                self.payload["risk_assessment"]["score"] = score
                self.route("rejected", "contract.invalid")
        self.payload["risk_assessment"]["score"] = 75
        self.payload["finding"]["affected_workspace_ids"] *= 2
        self.route("rejected", "contract.invalid")

    def test_missing_required_field_is_explicit_rejection(self):
        del self.payload["risk_assessment"]["score"]
        self.route("rejected", "contract.invalid")

    def test_result_and_wire_copy_cannot_mutate_retained_decision(self):
        decision = self.route("alerts_created")
        with self.assertRaises(FrozenInstanceError):
            decision.status = "rejected"
        wire = to_dict(decision)
        wire["alerts"][0]["claim_refs"][0]["evidence_ids"].clear()
        self.payload["finding"]["summary"] = "changed caller-owned dictionary"
        self.assertEqual(("evidence-demo-1",), self.store.decisions[0].alerts[0].claim_refs[0].evidence_ids)
        self.assertNotEqual(self.payload["finding"]["summary"], decision.alerts[0].summary)

    def test_naive_clock_cannot_produce_a_decision(self):
        self.core.clock = lambda: datetime(2026, 12, 3)
        with self.assertRaises(ValueError):
            self.core.route(self.payload)
        self.assertEqual((), self.store.decisions)

    def test_claim_projection_does_not_disclose_unused_evidence(self):
        self.context.claims[(self.claim.repository_id, self.claim.claim_id)] = replace(
            self.claim, evidence_ids=("evidence-demo-1", "unrelated-evidence"))
        decision = self.route("alerts_created")
        self.assertNotIn("unrelated-evidence", json.dumps(to_dict(decision)))

    def test_wire_contract_round_trip(self):
        self.assertEqual(self.payload, to_dict(RoutingRequest.from_dict(self.payload)))

    def test_test_doubles_are_explicit_and_fail_closed_without_fixtures(self):
        self.assertFalse(self.store.durable)
        self.assertTrue(self.store.test_only)
        self.assertIsNone(FakeClaimContext().get_claim_for_analysis("repo", "claim"))
        self.assertIsNone(FakeRepositoryPolicies().get_policy("repo"))
        self.assertFalse(FakeMembership().is_repository_member("repo", "workspace"))


if __name__ == "__main__":
    unittest.main()
