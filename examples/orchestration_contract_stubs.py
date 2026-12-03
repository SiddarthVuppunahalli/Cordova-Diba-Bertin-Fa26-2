"""EXPLICIT LOCAL CONTRACT STUBS. Fabricated facts; never production services.

Only for tests/demos of HTTP clients. Does not implement real admission,
registration, policy management, lifecycle, or channel notification.
"""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from threading import Thread

from insync.contracts.routing import Alert, to_dict
from insync.orchestration.json_io import decode_object
from insync.orchestration.testing_delivery import SqliteTestNotificationInbox


class ContractStubState:
    test_only = True

    def __init__(self, directory, credentials):
        fixture = json.loads((Path(__file__).parent / "fixtures/upstream-context.json").read_text())
        self.claim = fixture["claims"][0]
        self.policy = fixture["policies"][0]
        self.is_member = True
        self.membership_status = 200
        self.claim_status = 200
        self.policy_status = 200
        self.notification_status = 200
        self.credentials = credentials
        self.calls = []  # Method + raw path only; never record Authorization.
        self.inbox = SqliteTestNotificationInbox(Path(directory) / "contract-stub-inbox.sqlite")


@contextmanager
def contract_stubs(state):
    class Handler(BaseHTTPRequestHandler):
        def write_json(self, status, body):
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def do_GET(self):
            state.calls.append(("GET", self.path))
            prefix = "/v1/repositories/repository-demo"
            if self.path == prefix + "/claims/claim-demo-1/analysis-reference":
                credential, status, body = "shared_context", state.claim_status, state.claim
            elif self.path == prefix + "/notification-policy":
                credential, status, body = "policy", state.policy_status, state.policy
            elif self.path == prefix + "/workspaces/workspace-consumer/membership":
                credential, status = "membership", state.membership_status
                body = {"contract_version": "0.1", "repository_id": "repository-demo",
                        "workspace_id": "workspace-consumer", "is_member": state.is_member}
            else:
                self.write_json(404, {"detail": "Explicit contract stub has no fixture"})
                return
            if self.headers.get("Authorization") != "Bearer " + state.credentials[credential]:
                self.write_json(403, {"detail": "Contract stub service credential denied"})
                return
            self.write_json(status, body)

        def do_POST(self):
            state.calls.append(("POST", self.path))
            if self.path != "/v1/accept":
                self.write_json(404, {"detail": "Unknown contract stub endpoint"})
                return
            if self.headers.get("Authorization") != "Bearer " + state.credentials["notification"]:
                self.write_json(403, {"detail": "Contract stub service credential denied"})
                return
            if state.notification_status != 200:
                self.write_json(state.notification_status, {"detail": "Simulated Notification unavailable"})
                return
            alert = Alert.from_dict(decode_object(self.rfile.read(int(self.headers["Content-Length"]))))
            self.write_json(200, to_dict(state.inbox.accept(alert)))

        def log_message(self, *_):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=lambda: server.serve_forever(poll_interval=0.01), daemon=True)
    thread.start()
    try:
        yield "http://127.0.0.1:" + str(server.server_port)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def integration_config(directory, origin):
    config = json.loads((Path(__file__).parent / "fixtures/orchestration-integration.json").read_text())
    config["database"] = str(Path(directory) / "integration.sqlite")
    for options in config["upstreams"].values():
        # Keep the proposed path; replace only the origin for explicit local proof.
        path = "/v1/" + options["endpoint_template"].split("/v1/", 1)[1]
        options["endpoint_template"] = origin + path
        options["allow_insecure_loopback"] = True
    config["notification"]["endpoint"] = origin + "/v1/accept"
    config["notification"]["allow_insecure_loopback"] = True
    return config
