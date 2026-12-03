"""Real loopback HTTP API + worker + test receiver. No external service calls."""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import socket
from tempfile import TemporaryDirectory
from threading import Event, Thread
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from insync.contracts.routing import Alert, to_dict
from insync.orchestration.api import create_app
from insync.orchestration.app import build_development_runtime, run_worker
from insync.orchestration.json_io import decode_object
from insync.orchestration.testing_delivery import SqliteTestNotificationInbox


@contextmanager
def test_receiver(directory, token):
    """Explicit test server that durably deduplicates, with no real notifications."""
    inbox = SqliteTestNotificationInbox(directory / "notification-test-inbox.sqlite")
    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.headers.get("Authorization") != "Bearer " + token:
                self.send_error(401)
                return
            alert = Alert.from_dict(decode_object(self.rfile.read(int(self.headers["Content-Length"]))))
            receipt = inbox.accept(alert)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(to_dict(receipt)).encode())

        def log_message(self, *_):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Receiver)
    thread = Thread(target=lambda: server.serve_forever(poll_interval=0.01), daemon=True)
    thread.start()
    try:
        yield "http://127.0.0.1:" + str(server.server_port) + "/accept", inbox
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@contextmanager
def api_server(application):
    import uvicorn
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(128)
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(application, access_log=False,
                                          log_level="critical", lifespan="off"))
    thread = Thread(target=lambda: server.run(sockets=[listener]), daemon=True)
    thread.start()
    try:
        for _ in range(500):
            if server.started:
                break
            if not thread.is_alive():
                raise RuntimeError("Local API startup failed")
            Event().wait(0.01)
        else:
            raise RuntimeError("Local API startup timed out")
        yield "http://127.0.0.1:" + str(port)
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        listener.close()
        if thread.is_alive():
            raise RuntimeError("Local API did not stop cleanly")


def main():
    print("InSync application demo: LOOPBACK HTTP / FABRICATED UPSTREAM / TEST NOTIFICATION SERVER")
    print("Credentials are temporary and never printed. No external messages are sent.\n")
    with TemporaryDirectory(prefix="insync-app-demo-") as temporary:
        directory = Path(temporary)
        fixtures = Path(__file__).parent / "fixtures"
        api_token, notification_token = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        with test_receiver(directory, notification_token) as (endpoint, inbox):
            config = json.loads((fixtures / "orchestration-app.json").read_text())
            config["database"] = str(directory / "routing.sqlite")
            config["upstream_fixture"] = str((fixtures / "upstream-context.json").resolve())
            config["notification"] = {"type": "http", "endpoint": endpoint,
                                       "token_env": "INSYNC_DEMO_NOTIFICATION_TOKEN",
                                       "timeout_seconds": 5, "allow_insecure_loopback": True}
            config_path = directory / "application.json"
            config_path.write_text(json.dumps(config))
            runtime = build_development_runtime(
                config_path, allow_test_adapters=True,
                environment={"INSYNC_DEV_API_TOKEN": api_token,
                             "INSYNC_DEMO_NOTIFICATION_TOKEN": notification_token})
            app = create_app(runtime.core, runtime.store, runtime.authentication,
                             mode="development", allow_test_adapters=True,
                             extra_adapters=(runtime.notification,))
            with api_server(app) as base:
                opener = build_opener(ProxyHandler({}))
                def call(path, body=None, *, authenticated=True):
                    headers = {"Content-Type": "application/json"}
                    if authenticated:
                        headers["Authorization"] = "Bearer " + api_token
                    request = Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                      headers=headers, method="POST" if body is not None else "GET")
                    try:
                        with opener.open(request, timeout=5) as response:
                            return response.status, json.loads(response.read())
                    except HTTPError as error:
                        try:
                            return error.code, json.loads(error.read())
                        finally:
                            error.close()

                prefix = "/v1/repositories/repository-demo"
                candidate = json.loads((fixtures / "routing-request.json").read_text())
                assert call("/healthz")[1]["test_adapters"] is True
                print("1. Health explicitly advertises development/test composition")
                assert call(prefix + "/routing-decisions", candidate, authenticated=False)[0] == 401
                print("2. Unauthenticated publication rejected: 401")
                code, submitted = call(prefix + "/routing-decisions", candidate)
                assert code == 200 and submitted["receipt"]["durable"] is True
                alert_id = submitted["decision"]["alerts"][0]["alert_id"]
                print("3. Authenticated publication committed with an actor-linked durable receipt")
                assert call(prefix + "/deliveries/" + alert_id)[1]["status"] == "pending"
                print("4. Authenticated inspection shows pending delivery")
                assert run_worker(runtime, once=True) == 0
                state = call(prefix + "/deliveries/" + alert_id)[1]
                assert state["status"] == "accepted" and len(inbox.receipts) == 1
                print("5. Worker POSTs through HTTP Notification adapter; test receiver commits receipt")
                assert call(prefix + "/routing-decisions", candidate)[1] == submitted
                assert len(inbox.receipts) == 1
                print("6. Repeated API publication preserves decision, caller receipt, and one consumer record")
                attempts = call(prefix + "/deliveries/" + alert_id + "/attempts")[1]["items"]
                assert len(attempts) == 1 and attempts[0]["outcome"] == "accepted"
                print("7. Authenticated attempt audit records accepted handoff")
    print("\nLocal servers stopped; temporary demo files removed.")


if __name__ == "__main__":
    main()
