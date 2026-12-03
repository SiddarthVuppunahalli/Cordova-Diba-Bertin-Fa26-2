from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from examples.orchestration_contract_stubs import ContractStubState, contract_stubs, integration_config
from insync.contracts.routing import ContractError
from insync.orchestration.app import build_runtime, run_worker
from insync.orchestration.http_upstream import HttpClaimContext, HttpMembership, HttpRepositoryPolicies
from insync.orchestration.ports import DependencyUnavailable


FIXTURES = Path(__file__).resolve().parents[1] / "examples/fixtures"


class UpstreamTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.credentials = {name: char * 40 for name, char in (
            ("shared_context", "c"), ("policy", "p"), ("membership", "m"), ("notification", "n"))}
        self.environment = {"INSYNC_SHARED_CONTEXT_TOKEN": self.credentials["shared_context"],
                            "INSYNC_POLICY_TOKEN": self.credentials["policy"],
                            "INSYNC_MEMBERSHIP_TOKEN": self.credentials["membership"],
                            "INSYNC_NOTIFICATION_TOKEN": self.credentials["notification"],
                            "INSYNC_INTEGRATION_API_TOKEN": "a" * 40}
        self.state = ContractStubState(self.root, self.credentials)
        self.origin = self.enterContext(contract_stubs(self.state)) if hasattr(self, "enterContext") else None
        if self.origin is None:  # Python 3.10 unittest lacks enterContext.
            context = contract_stubs(self.state)
            self.origin = context.__enter__()
            self.addCleanup(context.__exit__, None, None, None)
        self.config = integration_config(self.root, self.origin)
        self.path = self.root / "integration.json"
        self.payload = json.loads((FIXTURES / "routing-request.json").read_text())

    def runtime(self, **kwargs):
        self.path.write_text(json.dumps(self.config))
        return build_runtime(self.path, environment=self.environment, **kwargs)

    def adapters(self):
        runtime = self.runtime()
        return runtime.core.claims, runtime.core.policies, runtime.membership

    def test_all_ports_use_auth_and_return_typed_correlated_results(self):
        claims, policies, members = self.adapters()
        self.assertEqual([], self.state.calls, "Startup must not contact upstream services")
        claim = claims.get_claim_for_analysis("repository-demo", "claim-demo-1")
        self.assertEqual("verification-demo-1", claim.decision_id)
        self.assertEqual("manifest-demo-1", claim.manifest_id)
        self.assertEqual(70, policies.get_policy("repository-demo").alert_threshold)
        self.assertIs(members.is_repository_member("repository-demo", "workspace-consumer"), True)
        self.assertEqual(3, len(self.state.calls))

    def test_no_membership_cache_and_explicit_false_is_denial(self):
        _, _, members = self.adapters()
        self.assertIs(members.is_repository_member("repository-demo", "workspace-consumer"), True)
        self.state.is_member = False
        self.assertIs(members.is_repository_member("repository-demo", "workspace-consumer"), False)
        self.assertEqual(2, len(self.state.calls))

    def test_404_is_missing_for_each_port_and_never_membership_false(self):
        claims, policies, members = self.adapters()
        self.state.claim_status = self.state.policy_status = self.state.membership_status = 404
        self.assertIsNone(claims.get_claim_for_analysis("repository-demo", "claim-demo-1"))
        self.assertIsNone(policies.get_policy("repository-demo"))
        self.assertIsNone(members.is_repository_member("repository-demo", "workspace-consumer"))

    def test_403_is_service_unavailability_not_recipient_denial(self):
        runtime = self.runtime()
        self.state.membership_status = 403
        with self.assertRaises(DependencyUnavailable):
            runtime.membership.is_repository_member("repository-demo", "workspace-consumer")
        result = runtime.core.route(self.payload)
        self.assertEqual("needs_more_evidence", result.status)
        self.assertEqual("dependency.unavailable", result.reason_code)
        self.assertEqual((), result.alerts)

    def test_wrong_service_credential_fails_closed(self):
        self.environment["INSYNC_POLICY_TOKEN"] = "wrong" * 10
        runtime = self.runtime()
        result = runtime.core.route(self.payload)
        self.assertEqual("needs_more_evidence", result.status)
        self.assertEqual((), result.alerts)

    def test_5xx_outage_is_explicit_and_does_not_admit_alerts(self):
        runtime = self.runtime()
        self.state.claim_status = 503
        result = runtime.core.route(self.payload)
        self.assertEqual("needs_more_evidence", result.status)
        self.assertEqual("dependency.unavailable", result.reason_code)

    def test_claim_repository_and_claim_identity_are_correlated(self):
        claims, _, _ = self.adapters()
        for field in ("repository_id", "claim_id"):
            with self.subTest(field=field):
                original = deepcopy(self.state.claim)
                self.state.claim[field] = "different"
                with self.assertRaises(ContractError):
                    claims.get_claim_for_analysis("repository-demo", "claim-demo-1")
                self.state.claim = original

    def test_policy_repository_is_correlated(self):
        _, policies, _ = self.adapters()
        self.state.policy["repository_id"] = "different"
        with self.assertRaises(ContractError):
            policies.get_policy("repository-demo")

    def test_member_shape_version_and_boolean_are_strict(self):
        _, _, members = self.adapters()
        for value in (1, "true", None, {}, []):
            with self.subTest(value=value):
                self.state.is_member = value
                with self.assertRaises(ContractError):
                    members.is_repository_member("repository-demo", "workspace-consumer")

    def test_unverified_attestation_and_unknown_source_fields_are_rejected(self):
        runtime = self.runtime()
        self.state.claim["verification_level"] = "attested_only"
        result = runtime.core.route(self.payload)
        self.assertEqual("rejected", result.status)
        self.assertEqual("dependency.invalid_response", result.reason_code)
        self.assertNotIn("attested_only", result.explanation)
        self.state.claim["verification_level"] = "local"
        self.state.claim["raw_source"] = "SECRET_UNFINISHED_SOURCE"
        self.payload["risk_assessment"]["idempotency_key"] = "new-risk-submission"
        result = runtime.core.route(self.payload)
        self.assertEqual("rejected", result.status)
        self.assertNotIn("SECRET_UNFINISHED_SOURCE", json.dumps(result.explanation))

    def test_unknown_contract_version_rejects_response(self):
        claims, _, _ = self.adapters()
        self.state.claim["contract_version"] = "99"
        with self.assertRaises(ContractError):
            claims.get_claim_for_analysis("repository-demo", "claim-demo-1")

    def test_oversized_or_non_object_response_is_not_usable(self):
        claims, _, _ = self.adapters()
        original = self.state.claim
        for response in ("not an object", dict(original, extra="x" * 65537)):
            with self.subTest(kind=type(response).__name__):
                self.state.claim = response
                with self.assertRaises(ContractError):
                    claims.get_claim_for_analysis("repository-demo", "claim-demo-1")

    def test_non_200_success_is_not_an_authoritative_lookup(self):
        claims, _, _ = self.adapters()
        self.state.claim_status = 202
        with self.assertRaises(ContractError):
            claims.get_claim_for_analysis("repository-demo", "claim-demo-1")

    def test_opaque_identifiers_are_encoded_as_segments(self):
        claims, _, _ = self.adapters()
        self.assertIsNone(claims.get_claim_for_analysis("team/repository", "claim?other#fragment"))
        requested = self.state.calls[-1][1]
        self.assertIn("team%2Frepository", requested)
        self.assertIn("claim%3Fother%23fragment", requested)
        before = len(self.state.calls)
        with self.assertRaises(ContractError):
            claims.get_claim_for_analysis("..", "claim")
        self.assertEqual(before, len(self.state.calls))

    def test_redirect_is_not_followed_and_timeout_never_echoes_exception_text(self):
        claims, _, _ = self.adapters()
        self.state.claim_status = 307
        with self.assertRaises(DependencyUnavailable):
            claims.get_claim_for_analysis("repository-demo", "claim-demo-1")
        self.assertEqual(1, len(self.state.calls))
        with patch.object(claims._lookup._opener, "open", side_effect=TimeoutError("SECRET_PROVIDER")):
            with self.assertRaises(DependencyUnavailable) as error:
                claims.get_claim_for_analysis("repository-demo", "claim-demo-1")
        self.assertNotIn("SECRET_PROVIDER", str(error.exception))

    def test_invalid_template_origin_fields_or_transport_options_are_refused(self):
        template = "https://context.example/v1/repositories/{repository_id}/claims/{claim_id}"
        invalid = (
            template.replace("{claim_id}", "{other_id}"),
            template.replace("{claim_id}", "{claim_id!r}"),
            template.replace("{claim_id}", "{claim_id:>10}"),
            template + "/{claim_id}",
            template.replace("context.example", "{repository_id}.example").replace("/{repository_id}", "/repo"),
            template.replace("https://", "http://"),
            template + "?secret=token", template + "#fragment",
        )
        for endpoint in invalid:
            with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                HttpClaimContext(endpoint, "c" * 40)
        with self.assertRaises(ValueError):
            HttpClaimContext(template, "c" * 40, timeout_seconds=True)
        with self.assertRaises(ValueError):
            HttpClaimContext(template, "c" * 40, timeout_seconds=float("nan"))

    def test_integration_configuration_has_no_fixture_override(self):
        self.config["upstream_fixture"] = "should-never-load.json"
        with self.assertRaises(ValueError):
            self.runtime()
        del self.config["upstream_fixture"]
        with self.assertRaises(ValueError):
            self.runtime(allow_test_adapters=True)
        self.config["notification"] = {"type": "test_inbox", "database": "fake.sqlite"}
        with self.assertRaises(ValueError):
            self.runtime()

    def test_production_requires_tls_and_rejects_insecure_opt_in_even_for_https(self):
        self.config["mode"] = "production"
        with self.assertRaises(ValueError):
            self.runtime()
        self.config = json.loads((FIXTURES / "orchestration-integration.json").read_text())
        self.config["mode"] = "production"
        self.config["database"] = str(self.root / "production.sqlite")
        runtime = self.runtime()
        self.assertEqual("production", runtime.mode)
        self.assertEqual([], self.state.calls)
        self.config["upstreams"]["policy"]["allow_insecure_loopback"] = True
        with self.assertRaises(ValueError):
            self.runtime()

    def test_missing_service_credentials_are_not_guessed(self):
        del self.environment["INSYNC_MEMBERSHIP_TOKEN"]
        with self.assertRaises(ValueError) as error:
            self.runtime()
        self.assertNotIn("m" * 40, str(error.exception))
        self.assertFalse((self.root / "integration.sqlite").exists())

    def test_routing_and_worker_use_all_http_ports_and_recheck_revocation(self):
        runtime = self.runtime()
        decision = runtime.core.route(self.payload)
        self.assertEqual("alerts_created", decision.status)
        self.assertFalse(any(getattr(port, "test_only", False) for port in (
            runtime.core.claims, runtime.core.policies, runtime.membership, runtime.notification)))
        self.assertEqual(3, len(self.state.calls))
        self.state.is_member = False
        self.assertEqual(0, run_worker(runtime, once=True))
        record = runtime.store.get_delivery(decision.alerts[0].alert_id)
        self.assertEqual("blocked", record.status)
        self.assertEqual(4, len(self.state.calls))
        self.assertEqual((), self.state.inbox.receipts)

    def test_worker_contract_error_retries_without_calling_notification(self):
        runtime = self.runtime()
        decision = runtime.core.route(self.payload)
        self.state.is_member = "invalid-boolean"
        self.assertEqual(0, run_worker(runtime, once=True))
        record = runtime.store.get_delivery(decision.alerts[0].alert_id)
        self.assertEqual("pending", record.status)
        self.assertEqual("delivery.invalid_dependency", record.last_reason)
        self.assertEqual((), self.state.inbox.receipts)

    def test_worker_service_403_retries_instead_of_blocking_recipient(self):
        runtime = self.runtime()
        decision = runtime.core.route(self.payload)
        self.state.membership_status = 403
        self.assertEqual(0, run_worker(runtime, once=True))
        record = runtime.store.get_delivery(decision.alerts[0].alert_id)
        self.assertEqual("pending", record.status)
        self.assertEqual("delivery.dependency_unavailable", record.last_reason)
        self.assertEqual((), self.state.inbox.receipts)

    def test_immutable_routing_retry_does_not_repeat_upstream_queries(self):
        runtime = self.runtime()
        decision = runtime.core.route(self.payload)
        before = len(self.state.calls)
        self.state.claim_status = 503
        repeated = runtime.core.route(self.payload)
        self.assertEqual(decision, repeated)
        self.assertEqual(before, len(self.state.calls))


if __name__ == "__main__":
    unittest.main()
