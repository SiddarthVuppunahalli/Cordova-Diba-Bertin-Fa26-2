"""Real HTTP on every port, with EXPLICIT LOCAL CONTRACT STUBS / FABRICATED FACTS."""

from copy import deepcopy
import json
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from examples.orchestration_application_demo import api_server
from examples.orchestration_contract_stubs import ContractStubState, contract_stubs, integration_config
from insync.orchestration.api import create_app
from insync.orchestration.app import build_runtime, run_worker


def main():
    print("InSync integration demo: REAL HTTP ADAPTERS / EXPLICIT LOCAL CONTRACT STUBS")
    print("Repository facts are fabricated; no external services or real notifications are used.\n")
    with TemporaryDirectory(prefix="insync-upstream-demo-") as temporary:
        directory = Path(temporary)
        credentials = {name: secrets.token_urlsafe(32)
                       for name in ("shared_context", "policy", "membership", "notification", "api")}
        environment = {"INSYNC_SHARED_CONTEXT_TOKEN": credentials["shared_context"],
                       "INSYNC_POLICY_TOKEN": credentials["policy"],
                       "INSYNC_MEMBERSHIP_TOKEN": credentials["membership"],
                       "INSYNC_NOTIFICATION_TOKEN": credentials["notification"],
                       "INSYNC_INTEGRATION_API_TOKEN": credentials["api"]}
        state = ContractStubState(directory, credentials)
        with contract_stubs(state) as origin:
            config = integration_config(directory, origin)
            config_path = directory / "integration.json"
            config_path.write_text(json.dumps(config))
            runtime = build_runtime(config_path, environment=environment)
            app = create_app(runtime.core, runtime.store, runtime.authentication, mode=runtime.mode,
                             extra_adapters=(runtime.notification,))
            with api_server(app) as api_origin:
                opener = build_opener(ProxyHandler({}))
                def call(path, body=None):
                    request = Request(api_origin + path, method="POST" if body is not None else "GET",
                                      data=json.dumps(body).encode() if body is not None else None,
                                      headers={"Content-Type": "application/json",
                                               "Authorization": "Bearer " + credentials["api"]})
                    try:
                        with opener.open(request, timeout=10) as response:
                            return response.status, json.loads(response.read())
                    except HTTPError as error:
                        try:
                            return error.code, json.loads(error.read())
                        finally:
                            error.close()
                prefix = "/v1/repositories/repository-demo"
                candidate = json.loads((Path(__file__).parent / "fixtures/routing-request.json").read_text())
                health = call("/healthz")[1]
                assert health["mode"] == "integration" and health["test_adapters"] is False
                print("1. Integration composition uses HTTP adapters on all four external ports")
                code, publication = call(prefix + "/routing-decisions", candidate)
                assert code == 200 and publication["decision"]["status"] == "alerts_created"
                alert_id = publication["decision"]["alerts"][0]["alert_id"]
                assert len([method for method, _ in state.calls if method == "GET"]) == 3
                print("2. Routing resolves admitted metadata, policy, and membership over authenticated HTTP")
                assert run_worker(runtime, once=True) == 0
                assert call(prefix + "/deliveries/" + alert_id)[1]["status"] == "accepted"
                assert len(state.inbox.receipts) == 1
                print("3. Worker rechecks membership over HTTP and records a matching durable consumer receipt")
                before = len(state.calls)
                assert call(prefix + "/routing-decisions", candidate)[1] == publication
                assert len(state.calls) == before
                print("4. Duplicate publication reuses its decision without repeating upstream calls")
                revised = deepcopy(candidate)
                revised["finding"]["idempotency_key"] = "revocation-finding"
                revised["risk_assessment"]["idempotency_key"] = "revocation-risk"
                _, second = call(prefix + "/routing-decisions", revised)
                second_id = second["decision"]["alerts"][0]["alert_id"]
                state.is_member = False
                assert run_worker(runtime, once=True) == 0
                assert call(prefix + "/deliveries/" + second_id)[1]["status"] == "blocked"
                assert len(state.inbox.receipts) == 1
                print("5. Membership revoked upstream: delivery blocks without sending Notification")
                state.membership_status = 404
                state.is_member = True
                revised["finding"]["idempotency_key"] = "unknown-membership-finding"
                revised["risk_assessment"]["idempotency_key"] = "unknown-membership-risk"
                _, unknown = call(prefix + "/routing-decisions", revised)
                assert unknown["decision"]["status"] == "needs_more_evidence"
                print("6. Unknown membership fails closed; no permission is inferred from HTTP status")
    print("\nAll local servers stopped and temporary files removed. Credentials were never printed.")


if __name__ == "__main__":
    main()
