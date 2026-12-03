from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

try:
    import httpx
    from examples.orchestration_dashboard import dashboard_application
    from insync.orchestration.api import create_app
    from insync.orchestration.dashboard import install_demo_dashboard
except ImportError:
    httpx = None


@unittest.skipUnless(httpx, "Install runtime and test extras for dashboard checks")
class DashboardTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = TemporaryDirectory()
        self.context = dashboard_application(self.directory.name, origin="http://127.0.0.1:8079")
        self.app, self.controller = self.context.__enter__()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://127.0.0.1:8079")
        self.headers = {"X-InSync-Demo": "1", "Authorization": "Bearer " + self.controller.api_token}
        self.prefix = "/v1/repositories/repository-demo"

    async def asyncTearDown(self):
        await self.client.aclose()
        self.context.__exit__(None, None, None)
        self.directory.cleanup()

    async def controls(self, **changes):
        values = self.controller.controls() | changes
        return await self.client.post("/demo/controls", json=values, headers=self.headers)

    async def submit(self, *, score=75, key="dashboard-case"):
        payload = deepcopy(self.controller.candidate)
        payload["finding"]["idempotency_key"] = key + "-finding"
        payload["risk_assessment"]["idempotency_key"] = key + "-risk"
        payload["risk_assessment"]["score"] = score
        response = await self.client.post(self.prefix + "/routing-decisions", json=payload, headers=self.headers)
        self.assertEqual(200, response.status_code, response.text)
        return response.json()

    async def worker(self):
        response = await self.client.post("/demo/worker", json={}, headers=self.headers)
        self.assertEqual(200, response.status_code, response.text)
        return response.json()

    async def test_dashboard_shell_and_assets_are_local_and_contain_no_credentials(self):
        for path in ("/dashboard", "/dashboard/assets/dashboard.js", "/dashboard/assets/dashboard.css"):
            response = await self.client.get(path)
            self.assertEqual(200, response.status_code)
            self.assertNotIn(self.controller.api_token, response.text)
            self.assertEqual("no-store", response.headers["cache-control"])
            self.assertIn("frame-ancestors 'none'", response.headers["content-security-policy"])
        html = (await self.client.get("/dashboard")).text
        self.assertIn("Simulation", html)
        self.assertIn("No unfinished source", html)
        self.assertEqual(404, (await self.client.get("/dashboard/assets/unknown.json")).status_code)
        script = (await self.client.get("/dashboard/assets/dashboard.js")).text
        for unsafe in ("innerHTML", "localStorage", "sessionStorage", "document.write", "eval("):
            self.assertNotIn(unsafe, script)

    async def test_bootstrap_requires_custom_header_host_and_same_origin(self):
        for headers in ({}, {"X-InSync-Demo": "1", "Origin": "https://other.example"},
                        {"X-InSync-Demo": "1", "Host": "rebound.example:8079"}):
            response = await self.client.get("/demo/session", headers=headers)
            self.assertEqual(403, response.status_code)
            self.assertNotIn(self.controller.api_token, response.text)
        session = await self.client.get("/demo/session", headers={"X-InSync-Demo": "1"})
        self.assertEqual(200, session.status_code)
        self.assertEqual(self.controller.api_token, session.json()["api_token"])
        self.assertEqual("repository-demo", session.json()["repository_id"])
        self.assertNotIn("credentials", session.json())

    async def test_demo_data_and_controls_require_bearer_and_reject_cross_origin(self):
        response = await self.client.get("/demo/state", headers={"X-InSync-Demo": "1"})
        self.assertEqual(401, response.status_code)
        response = await self.client.post("/demo/worker", json={},
                                          headers=self.headers | {"Origin": "http://other.example"})
        self.assertEqual(403, response.status_code)
        preflight = await self.client.options("/demo/session", headers={
            "Origin": "https://other.example", "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "x-insync-demo"})
        self.assertNotIn("access-control-allow-origin", preflight.headers)

    async def test_real_api_submission_repeat_worker_and_durable_snapshot(self):
        publication = await self.submit()
        repeated = await self.submit()
        self.assertEqual(publication, repeated)
        state = (await self.client.get("/demo/state", headers=self.headers)).json()
        self.assertEqual(1, state["counts"]["decisions"])
        self.assertEqual(1, state["counts"]["queued"])
        self.assertEqual(1, state["delivery_total"])
        self.assertNotIn(self.controller.api_token, json.dumps(state))
        outcome = await self.worker()
        self.assertEqual("accepted", outcome["delivery"]["status"])
        state = (await self.client.get("/demo/state", headers=self.headers)).json()
        self.assertEqual(1, state["counts"]["accepted"])
        self.assertEqual(1, state["consumer_receipts"])
        self.assertEqual([], (await self.worker())["delivery"] or [])

    async def test_below_threshold_and_missing_reference_do_not_create_alerts(self):
        result = await self.submit(score=40)
        self.assertEqual("context_only", result["decision"]["status"])
        self.assertEqual([], result["decision"]["alerts"])
        self.assertEqual(200, (await self.controls(evidence="missing")).status_code)
        result = await self.submit(key="missing-evidence")
        self.assertEqual("needs_more_evidence", result["decision"]["status"])
        self.assertEqual([], result["decision"]["alerts"])

    async def test_revocation_blocks_and_explicit_operator_recovery_preserves_audit(self):
        publication = await self.submit()
        alert_id = publication["decision"]["alerts"][0]["alert_id"]
        await self.controls(membership="revoked")
        self.assertEqual("blocked", (await self.worker())["delivery"]["status"])
        await self.controls(membership="member")
        retry = await self.client.post(self.prefix + "/deliveries/" + alert_id + "/retry",
                                       headers=self.headers | {"Idempotency-Key": "dashboard-recovery"},
                                       json={"reason": "Demo membership restored", "additional_attempts": 1})
        self.assertEqual(200, retry.status_code)
        self.assertEqual("accepted", (await self.worker())["delivery"]["status"])
        attempts = self.controller.runtime.store.list_attempts(alert_id)
        self.assertEqual(["blocked", "accepted"], [item["outcome"] for item in attempts])
        self.assertEqual(1, len(self.controller.runtime.store.list_operator_actions(alert_id)))

    async def test_notification_outage_is_a_real_failed_http_attempt_not_fake_ui_state(self):
        await self.controls(notification="offline")
        publication = await self.submit()
        alert_id = publication["decision"]["alerts"][0]["alert_id"]
        outcome = await self.worker()
        self.assertEqual("pending", outcome["delivery"]["status"])
        self.assertEqual(1, outcome["delivery"]["attempts"])
        self.assertEqual("delivery.dependency_unavailable", outcome["delivery"]["last_reason"])
        self.assertEqual(0, len(self.controller.stub_state.inbox.receipts))
        await self.controls(notification="online")
        self.assertEqual(1, len(self.controller.runtime.store.list_attempts(alert_id)))
        self.assertEqual("pending", self.controller.runtime.store.get_delivery(alert_id).status)

    async def test_controls_are_closed_bounded_and_do_not_delete_durable_state(self):
        await self.submit()
        original = len(self.controller.runtime.store.decisions)
        for changes in ({"threshold": True}, {"threshold": 101}, {"membership": "everyone"}, {"source": "secret"}):
            result = await self.controls(**changes)
            self.assertEqual(422, result.status_code)
        result = await self.client.post("/demo/controls", content=b"x" * 8193,
                                       headers=self.headers | {"Content-Type": "application/json"})
        self.assertEqual(413, result.status_code)
        await self.controls(threshold=50)
        self.assertEqual(original, len(self.controller.runtime.store.decisions))
        self.assertEqual(422, (await self.client.post("/demo/worker", json={"all": True}, headers=self.headers)).status_code)

    async def test_normal_factory_has_no_dashboard_or_bootstrap_and_cannot_install_in_production(self):
        normal = create_app(self.controller.runtime.core, self.controller.runtime.store,
                            self.controller.runtime.authentication, mode="production")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=normal), base_url="http://127.0.0.1:8079") as client:
            for path in ("/dashboard", "/demo/session", "/demo/state"):
                self.assertEqual(404, (await client.get(path, headers=self.headers)).status_code)
        with self.assertRaises(ValueError):
            install_demo_dashboard(normal, self.controller, origin="http://127.0.0.1:8079", allow_demo_controls=True)
        with self.assertRaises(ValueError):
            install_demo_dashboard(self.app, self.controller, origin="http://public.example", allow_demo_controls=True)


if __name__ == "__main__":
    unittest.main()
