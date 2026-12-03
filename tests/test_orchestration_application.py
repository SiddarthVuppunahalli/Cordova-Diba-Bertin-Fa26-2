import asyncio
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import patch

from insync.contracts.routing import AdmittedClaimReference, RepositoryPolicy, to_dict
from insync.orchestration.app import build_development_runtime, run_worker
from insync.orchestration.auth import EnvironmentTokenAuthenticator
from insync.orchestration.delivery import DeliveryWorker
from insync.orchestration.http_notification import HttpNotificationAdapter
from insync.orchestration.ports import DependencyUnavailable, InvalidNotificationReceipt
from insync.orchestration.service import Orchestrator
from insync.orchestration.sqlite_store import SCHEMA, SqliteRoutingStore, encode
from insync.orchestration.testing import (
    FakeClaimContext, FakeMembership, FakeRepositoryPolicies, InMemoryRoutingStore,
)
from insync.orchestration.testing_delivery import SqliteTestNotificationInbox

try:
    import httpx
    from insync.orchestration.api import create_app
except ImportError:
    httpx = None
    create_app = None

FIXTURES = Path(__file__).resolve().parents[1] / "examples/fixtures"
REPOSITORY = "/v1/repositories/repository-demo"
TOKENS = {"SUBMIT_TOKEN": "s" * 40, "READ_TOKEN": "r" * 40,
          "OP_TOKEN": "o" * 40, "OTHER_TOKEN": "x" * 40, "FULL_TOKEN": "f" * 40}


def components(store):
    claims = FakeClaimContext((AdmittedClaimReference(
        "0.1", "repository-demo", "claim-demo-1", "workspace-producer", "manifest-demo-1",
        "verification-demo-1", "local", ("evidence-demo-1",)),))
    policies = FakeRepositoryPolicies((RepositoryPolicy(
        "0.1", "policy-demo", "revision-1", "repository-demo", 70),))
    members = FakeMembership((("repository-demo", "workspace-consumer"),))
    return Orchestrator(claims, policies, members, store), members


def payload():
    return json.loads((FIXTURES / "routing-request.json").read_text())


def auth():
    entries = []
    for name, repositories, permissions in (
        ("SUBMIT", ["repository-demo"], ["routing:submit"]),
        ("READ", ["repository-demo"], ["routing:read", "delivery:read"]),
        ("OP", ["repository-demo"], ["delivery:read", "delivery:retry"]),
        ("OTHER", ["another-repository"], ["routing:read", "delivery:read", "routing:submit"]),
        ("FULL", ["repository-demo", "another-repository"],
         ["routing:submit", "routing:read", "delivery:read", "delivery:retry"]),
    ):
        entries.append({"subject_id": name.lower(), "repositories": repositories,
                        "permissions": permissions, "token_env": name + "_TOKEN"})
    return EnvironmentTokenAuthenticator(entries, environment=TOKENS)


@unittest.skipUnless(httpx and create_app, "Install runtime and test extras for API checks")
class ApplicationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.store = SqliteRoutingStore(self.root / "routing.sqlite")
        self.core, self.members = components(self.store)
        self.application = create_app(self.core, self.store, auth(), mode="development", allow_test_adapters=True)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.application), base_url="http://test")
        self.request = payload()

    async def asyncTearDown(self):
        await self.client.aclose()
        self.directory.cleanup()

    def headers(self, token="SUBMIT", **extra):
        return {"Authorization": "Bearer " + TOKENS[token + "_TOKEN"], **extra}

    async def submit(self):
        response = await self.client.post(REPOSITORY + "/routing-decisions", json=self.request, headers=self.headers())
        self.assertEqual(200, response.status_code, response.text)
        return response.json()

    async def blocked(self):
        result = await self.submit()
        alert_id = result["decision"]["alerts"][0]["alert_id"]
        self.members.memberships.clear()
        inbox = SqliteTestNotificationInbox(self.root / "inbox.sqlite")
        DeliveryWorker(self.store, inbox, self.members).deliver_one()
        self.assertEqual("blocked", self.store.get_delivery(alert_id).status)
        return alert_id

    async def test_public_health_advertises_development_and_docs_are_not_exposed(self):
        result = await self.client.get("/healthz")
        self.assertEqual({"status": "ok", "mode": "development", "test_adapters": True}, result.json())
        self.assertEqual("no-store", result.headers["cache-control"])
        for path in ("/docs", "/redoc", "/openapi.json"):
            self.assertEqual(404, (await self.client.get(path)).status_code)

    async def test_auth_and_permissions_precede_body_parsing_and_mutation(self):
        for headers, code in (({}, 401), ({"Authorization": "Bearer invalid"}, 401),
                              (self.headers("READ"), 403), (self.headers("OTHER"), 403)):
            response = await self.client.post(REPOSITORY + "/routing-decisions", content=b"bad secret body", headers=headers)
            self.assertEqual(code, response.status_code)
            self.assertNotIn("secret body", response.text)
        self.assertEqual((), self.store.decisions)

    async def test_submit_has_durable_actor_receipt_and_retry_reuses_it(self):
        first = await self.submit()
        repeated = await self.submit()
        self.assertEqual(first, repeated)
        self.assertEqual("submit", first["receipt"]["actor_id"])
        self.assertTrue(first["receipt"]["durable"])
        self.assertEqual(first["decision"]["decision_id"], first["receipt"]["decision_id"])
        self.assertEqual(1, len(self.store.decisions))
        reopened = SqliteRoutingStore(self.store.path)
        receipt = reopened.record_api_receipt("repository-demo", "submit", first["decision"]["decision_id"],
                                             datetime.now(timezone.utc))
        self.assertEqual(first["receipt"], receipt)

    async def test_scope_mismatch_is_forbidden_before_routing(self):
        self.request["finding"]["repository_id"] = "another-repository"
        response = await self.client.post(REPOSITORY + "/routing-decisions", json=self.request, headers=self.headers())
        self.assertEqual(403, response.status_code)
        self.assertEqual((), self.store.decisions)

    async def test_cross_repository_queries_do_not_disclose_existing_records(self):
        result = await self.submit()
        decision_id = result["decision"]["decision_id"]
        alert_id = result["decision"]["alerts"][0]["alert_id"]
        prefix = "/v1/repositories/another-repository"
        for suffix in ("/routing-decisions/" + decision_id, "/deliveries/" + alert_id,
                       "/deliveries/" + alert_id + "/attempts", "/deliveries/" + alert_id + "/operator-actions"):
            response = await self.client.get(prefix + suffix, headers=self.headers("FULL"))
            self.assertEqual(404, response.status_code)
        response = await self.client.get(prefix + "/deliveries", headers=self.headers("FULL"))
        self.assertEqual([], response.json()["items"])

    async def test_read_and_pagination_are_scoped_and_bounded(self):
        result = await self.submit()
        decision_id = result["decision"]["decision_id"]
        response = await self.client.get(REPOSITORY + "/routing-decisions/" + decision_id, headers=self.headers("READ"))
        self.assertEqual(result["decision"], response.json())
        response = await self.client.get(REPOSITORY + "/deliveries?limit=1&status=pending", headers=self.headers("READ"))
        self.assertEqual(1, len(response.json()["items"]))
        for query in ("limit=101", "limit=0", "offset=-1", "offset=99999999999999999999999",
                      "status=secret-invalid-state", "limit=1&limit=2"):
            response = await self.client.get(REPOSITORY + "/deliveries?" + query, headers=self.headers("READ"))
            self.assertEqual(422, response.status_code)
            self.assertNotIn("secret-invalid-state", response.text)

    async def test_operator_action_requires_permission_and_a_request_key(self):
        alert_id = await self.blocked()
        path = REPOSITORY + "/deliveries/" + alert_id + "/retry"
        command = {"reason": "Permission restored", "additional_attempts": 1}
        self.assertEqual(403, (await self.client.post(path, json=command, headers=self.headers("READ"))).status_code)
        self.assertEqual(422, (await self.client.post(path, json=command, headers=self.headers("OP"))).status_code)
        self.assertEqual((), self.store.list_operator_actions(alert_id))

    async def test_operator_retry_is_actor_audited_and_idempotent_after_reopen(self):
        alert_id = await self.blocked()
        path = REPOSITORY + "/deliveries/" + alert_id + "/retry"
        command = {"reason": "Permission restored", "additional_attempts": 2}
        headers = self.headers("OP", **{"Idempotency-Key": "recovery-request-1"})
        first, second = await asyncio.gather(
            self.client.post(path, json=command, headers=headers), self.client.post(path, json=command, headers=headers))
        self.assertEqual(200, first.status_code)
        self.assertEqual(first.json()["action"], second.json()["action"])
        self.assertEqual("op", first.json()["action"]["actor_id"])
        self.assertEqual(7, self.store.get_delivery(alert_id).max_attempts)
        reopened = SqliteRoutingStore(self.store.path)
        again = reopened.retry_failed(alert_id, reason=command["reason"], additional_attempts=2,
                                      actor_id="op", request_key="recovery-request-1", now=datetime.now(timezone.utc))
        self.assertEqual(first.json()["action"], again)
        self.assertEqual(1, len(reopened.list_operator_actions(alert_id)))
        changed = dict(command, additional_attempts=3)
        self.assertEqual(409, (await self.client.post(path, json=changed, headers=headers)).status_code)
        self.assertEqual(7, self.store.get_delivery(alert_id).max_attempts)

    async def test_malformed_inputs_and_content_types_never_echo_payload(self):
        path = REPOSITORY + "/routing-decisions"
        for content, content_type, code in (
            (b'{"secret":1,"secret":2}', "application/json", 400),
            (b'{"secret":NaN}', "application/json", 400),
            (b'{"secret":1e9999}', "application/json", 400),
            (b'{"secret":', "application/json", 400),
            (b'{"secret":"value"}', "application/json", 422),
            (b"secret", "text/plain", 415),
        ):
            response = await self.client.post(path, content=content, headers=self.headers(**{"Content-Type": content_type}))
            self.assertEqual(code, response.status_code, response.text)
            self.assertNotIn("secret", response.text)
        self.assertEqual((), self.store.decisions)

    async def test_streaming_body_limit_does_not_trust_content_length(self):
        async def content():
            yield b" " * 70
            yield b" " * 70
        with patch("insync.orchestration.api.MAX_BODY_BYTES", 100):
            response = await self.client.post(REPOSITORY + "/routing-decisions", content=content(),
                                              headers=self.headers(**{"Content-Type": "application/json"}))
        self.assertEqual(413, response.status_code)
        self.assertEqual((), self.store.decisions)

    async def test_receipt_write_failure_returns_503_then_retry_recovers_committed_decision(self):
        with patch.object(self.store, "record_api_receipt", side_effect=sqlite3.OperationalError("SECRET DATABASE")):
            response = await self.client.post(REPOSITORY + "/routing-decisions", json=self.request, headers=self.headers())
        self.assertEqual(503, response.status_code)
        self.assertNotIn("SECRET", response.text)
        self.assertEqual(1, len(self.store.decisions))
        committed = self.store.decisions[0]
        recovered = await self.submit()
        self.assertEqual(committed.decision_id, recovered["decision"]["decision_id"])
        self.assertEqual(1, len(self.store.list_deliveries()))

    async def test_logs_exclude_headers_payload_queries_and_exception_text(self):
        with self.assertLogs("insync.application", level="INFO") as logs:
            response = await self.client.post(REPOSITORY + "/routing-decisions?secret-query=SECRET_QUERY",
                                              content=b"SECRET_BODY", headers=self.headers(**{"Content-Type": "application/json"}))
        output = "\n".join(logs.output)
        for secret in ("SECRET_QUERY", "SECRET_BODY", TOKENS["SUBMIT_TOKEN"]):
            self.assertNotIn(secret, output)
        self.assertIn("/v1/repositories/{repository_id}/routing-decisions", output)
        self.assertIn("X-Request-ID".lower(), response.headers)


@contextmanager
def receiver(handler):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            status, headers, response = handler(self.path, self.headers, body)
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(response)

        def log_message(self, *_):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=lambda: server.serve_forever(poll_interval=0.01), daemon=True)
    thread.start()
    try:
        yield "http://127.0.0.1:" + str(server.server_port) + "/accept"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


class RuntimeAndTransportTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.core, self.members = components(InMemoryRoutingStore())
        self.alert = self.core.route(payload()).alerts[0]

    def adapter(self, endpoint):
        return HttpNotificationAdapter(endpoint, "n" * 40, allow_insecure_loopback=True)

    def receipt(self):
        return {"contract_version": "0.1", "receipt_id": "notification-receipt", "repository_id": self.alert.repository_id,
                "alert_id": self.alert.alert_id, "idempotency_key": self.alert.idempotency_key,
                "accepted_at": "2026-12-03T00:00:00Z", "durable": True}

    def test_real_loopback_http_transport_sends_auth_and_stable_key(self):
        seen = []
        def handle(path, headers, body):
            seen.append((headers.get("Authorization"), headers.get("Idempotency-Key"), json.loads(body)))
            return 200, {"Content-Type": "application/json"}, json.dumps(self.receipt()).encode()
        with receiver(handle) as endpoint:
            result = self.adapter(endpoint).accept(self.alert)
        self.assertEqual("notification-receipt", result.receipt_id)
        self.assertEqual("Bearer " + "n" * 40, seen[0][0])
        self.assertEqual(self.alert.idempotency_key, seen[0][1])
        self.assertEqual(to_dict(self.alert), seen[0][2])

    def test_redirect_is_not_followed_and_never_forwards_credentials(self):
        followed = []
        with receiver(lambda *args: (followed.append(args) or (200, {}, b""))) as target:
            with receiver(lambda *_: (307, {"Location": target}, b"")) as endpoint:
                with self.assertRaises(DependencyUnavailable):
                    self.adapter(endpoint).accept(self.alert)
        self.assertEqual([], followed)

    def test_invalid_response_size_type_json_or_scope_is_not_a_receipt(self):
        cases = (("text/plain", b"secret"), ("application/json", b"x" * 65537),
                 ("application/json", b'{"receipt_id":"one","receipt_id":"two"}'),
                 ("application/json", json.dumps(dict(self.receipt(), alert_id="wrong")).encode()))
        for content_type, body in cases:
            with self.subTest(content_type=content_type, size=len(body)):
                with receiver(lambda *_: (200, {"Content-Type": content_type}, body)) as endpoint:
                    with self.assertRaises(InvalidNotificationReceipt):
                        self.adapter(endpoint).accept(self.alert)

    def test_timeout_is_declared_without_exposing_error_text(self):
        adapter = HttpNotificationAdapter("https://notification.invalid/accept", "n" * 40)
        with patch.object(adapter._opener, "open", side_effect=TimeoutError("SECRET_PROVIDER")):
            with self.assertRaises(DependencyUnavailable) as result:
                adapter.accept(self.alert)
        self.assertNotIn("SECRET_PROVIDER", str(result.exception))

    def test_http_invalid_receipt_is_a_durable_retry_not_an_uncaught_worker_error(self):
        store = SqliteRoutingStore(self.root / "routing.sqlite")
        core, members = components(store)
        decision = core.route(payload())
        alert_id = decision.alerts[0].alert_id
        with receiver(lambda *_: (200, {"Content-Type": "application/json"}, b'{"bad":"receipt"}')) as endpoint:
            DeliveryWorker(store, self.adapter(endpoint), members).deliver_one()
        record = store.get_delivery(alert_id)
        self.assertEqual("pending", record.status)
        self.assertEqual("delivery.invalid_receipt", record.last_reason)
        self.assertEqual(1, len(store.list_attempts(alert_id)))

    def test_http_configuration_is_explicit_and_restricts_insecure_endpoints(self):
        for endpoint in ("http://example.com/accept", "https://user:password@example.com/accept",
                         "https://example.com/accept?token=secret", "https://example.com/#fragment"):
            with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                HttpNotificationAdapter(endpoint, "n" * 40, allow_insecure_loopback=True)
        with self.assertRaises(ValueError):
            HttpNotificationAdapter("http://127.0.0.1/accept", "n" * 40)
        with self.assertRaises(ValueError):
            HttpNotificationAdapter("https://example.com/accept", "n" * 40, timeout_seconds=60, lease_seconds=60)

    def config(self):
        config = json.loads((FIXTURES / "orchestration-app.json").read_text())
        config["database"] = str(self.root / "routing.sqlite")
        config["upstream_fixture"] = str(FIXTURES / "upstream-context.json")
        config["notification"]["database"] = str(self.root / "test-inbox.sqlite")
        path = self.root / "app.json"
        path.write_text(json.dumps(config))
        return path

    def test_fixture_composition_requires_opt_in_and_cannot_claim_production(self):
        path = self.config()
        with self.assertRaises(ValueError):
            build_development_runtime(path)
        config = json.loads(path.read_text())
        config["mode"] = "production"
        path.write_text(json.dumps(config))
        with self.assertRaises(ValueError):
            build_development_runtime(path, allow_test_adapters=True, environment={"INSYNC_DEV_API_TOKEN": "d" * 40})

    def test_worker_once_runs_without_api_credentials_and_stops_cleanly(self):
        runtime = build_development_runtime(self.config(), allow_test_adapters=True, require_api_auth=False, environment={})
        result = runtime.core.route(payload())
        alert_id = result.alerts[0].alert_id
        self.assertEqual(0, run_worker(runtime, once=True))
        self.assertEqual("accepted", runtime.store.get_delivery(alert_id).status)
        stopped = Event()
        stopped.set()
        self.assertEqual(0, run_worker(runtime, stop=stopped))

    def test_production_app_factory_rejects_test_and_non_durable_composition(self):
        if create_app is None:
            self.skipTest("Install runtime extra")
        store = SqliteRoutingStore(self.root / "routing.sqlite")
        core, _ = components(store)
        with self.assertRaises(ValueError):
            create_app(core, store, auth(), mode="production", allow_test_adapters=True)
        with self.assertRaises(ValueError):
            create_app(core, store, auth(), mode="development")
        with self.assertRaises(ValueError):
            create_app(self.core, self.core.store, auth(), mode="development", allow_test_adapters=True)

    def test_missing_or_reused_credentials_fail_without_secret_echo(self):
        entries = [{"subject_id": "principal", "repositories": ["repository-demo"],
                    "permissions": ["delivery:read"], "token_env": "TOKEN"}]
        with self.assertRaises(ValueError):
            EnvironmentTokenAuthenticator(entries, environment={})
        duplicate = entries + [dict(entries[0], subject_id="second")]
        with self.assertRaises(ValueError) as error:
            EnvironmentTokenAuthenticator(duplicate, environment={"TOKEN": "n" * 40})
        self.assertNotIn("n" * 40, str(error.exception))

    def test_v1_migration_preserves_decisions_alerts_attempts_and_legacy_actions(self):
        path = self.root / "legacy.sqlite"
        result = self.core.route(payload())
        alert = result.alerts[0]
        connection = sqlite3.connect(str(path))
        for statement in SCHEMA:
            connection.execute(statement)
        connection.execute("INSERT INTO decisions VALUES (?,?)", (result.decision_id, encode(result)))
        connection.execute("""INSERT INTO outbox
            (alert_id,repository_id,idempotency_key,decision_id,body,status,attempts,max_attempts,
             base_delay,max_delay,lease_seconds,available_at,last_reason)
            VALUES (?,?,?,?,?,'failed',1,1,1,1,10,0,'delivery.dependency_unavailable')""",
                           (alert.alert_id, alert.repository_id, alert.idempotency_key, result.decision_id, encode(alert)))
        connection.execute("INSERT INTO operator_actions VALUES (?,?,0,'retry','legacy reason',1,'delivery.operator_retry','0.1')",
                           ("legacy-action", alert.alert_id))
        connection.execute("INSERT INTO delivery_attempts VALUES ('legacy-lease',?,1,0,1,'failed','delivery.dependency_unavailable','delivery.handoff','0.1')",
                           (alert.alert_id,))
        connection.execute("PRAGMA user_version=1")
        connection.commit()
        connection.close()
        upgraded = SqliteRoutingStore(path)
        self.assertEqual((result,), upgraded.decisions)
        self.assertEqual("failed", upgraded.get_delivery(alert.alert_id).status)
        self.assertEqual("legacy-lease", upgraded.list_attempts(alert.alert_id)[0]["lease_token"])
        legacy = upgraded.list_operator_actions(alert.alert_id)[0]
        self.assertEqual("local-operator", legacy["actor_id"])
        self.assertEqual("repository-demo", legacy["repository_id"])
        upgraded.record_api_receipt("repository-demo", "api-caller", result.decision_id, datetime.now(timezone.utc))
        SqliteRoutingStore(path)  # Reopening v2 must not rerun ALTER TABLE.

    def test_failed_migration_rolls_back_column_changes_and_schema_version(self):
        path = self.root / "invalid-v1.sqlite"
        connection = sqlite3.connect(str(path))
        # Missing outbox makes migration's scope backfill fail after ALTER TABLE.
        connection.execute(SCHEMA[-1])
        connection.execute("PRAGMA user_version=1")
        connection.commit()
        connection.close()
        with self.assertRaises(sqlite3.OperationalError):
            SqliteRoutingStore(path)
        connection = sqlite3.connect(str(path))
        try:
            self.assertEqual(1, connection.execute("PRAGMA user_version").fetchone()[0])
            columns = [row[1] for row in connection.execute("PRAGMA table_info(operator_actions)")]
            self.assertNotIn("actor_id", columns)
            self.assertNotIn("request_key", columns)
        finally:
            connection.close()


if __name__ == "__main__":
    unittest.main()
