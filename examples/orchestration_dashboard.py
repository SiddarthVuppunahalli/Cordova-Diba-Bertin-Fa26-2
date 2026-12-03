"""Interactive local browser dashboard with explicit simulated upstream services."""

import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import secrets
import webbrowser

from examples.orchestration_contract_stubs import ContractStubState, contract_stubs, integration_config
from insync.orchestration.api import create_app
from insync.orchestration.app import build_runtime
from insync.orchestration.dashboard import DemoDashboardController, install_demo_dashboard


@contextmanager
def dashboard_application(directory, *, origin):
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    credentials = {name: secrets.token_urlsafe(32)
                   for name in ("shared_context", "policy", "membership", "notification", "api")}
    state = ContractStubState(directory, credentials)
    with contract_stubs(state) as upstream_origin:
        config = integration_config(directory, upstream_origin)
        config["delivery_policy"] = {"max_attempts": 3, "base_delay_seconds": 2,
                                     "max_delay_seconds": 8, "lease_seconds": 30}
        for settings in config["upstreams"].values():
            settings["timeout_seconds"] = 2
        config["notification"]["timeout_seconds"] = 2
        path = directory / "dashboard-runtime.json"
        path.write_text(json.dumps(config))  # Environment names only, no secrets.
        environment = {"INSYNC_SHARED_CONTEXT_TOKEN": credentials["shared_context"],
                       "INSYNC_POLICY_TOKEN": credentials["policy"],
                       "INSYNC_MEMBERSHIP_TOKEN": credentials["membership"],
                       "INSYNC_NOTIFICATION_TOKEN": credentials["notification"],
                       "INSYNC_INTEGRATION_API_TOKEN": credentials["api"]}
        runtime = build_runtime(path, environment=environment)
        candidate = json.loads((Path(__file__).parent / "fixtures/routing-request.json").read_text())
        controller = DemoDashboardController(runtime, state, credentials["api"], candidate)
        app = create_app(runtime.core, runtime.store, runtime.authentication, mode=runtime.mode,
                         extra_adapters=(runtime.notification,))
        install_demo_dashboard(app, controller, origin=origin, allow_demo_controls=True)
        yield app, controller


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--directory", type=Path, default=Path(".agent-local/orchestration/dashboard-state"))
    parser.add_argument("--no-browser", action="store_true")
    options = parser.parse_args(argv)
    if not 1 <= options.port <= 65535:
        parser.error("Choose a port from 1 to 65535")
    origin = "http://127.0.0.1:" + str(options.port)
    import uvicorn
    with dashboard_application(options.directory, origin=origin) as (application, _):
        url = origin + "/dashboard"
        print("InSync INTERACTIVE LOCAL DEMO: simulated upstream facts; no real notifications.")
        print("Dashboard: " + url)
        print("State: " + str(options.directory.resolve()))
        print("Keep this terminal running. Ctrl+C stops the API and local contract stubs.")
        print("Process alerts using the dashboard button; no background worker is running.")
        if not options.no_browser:
            # Open after startup via lifespan; no credentials appear in the URL.
            @application.on_event("startup")
            def open_dashboard():
                webbrowser.open(url)
        uvicorn.run(application, host="127.0.0.1", port=options.port, access_log=False)


if __name__ == "__main__":
    main()
