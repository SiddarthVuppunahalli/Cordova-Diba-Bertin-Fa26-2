"""Explicit local runtime. python -m insync.orchestration.app --help"""

import argparse
from dataclasses import dataclass
import json
import logging
import math
import os
import sqlite3
from pathlib import Path
import sys
from threading import Event

from insync.contracts.delivery import DeliveryPolicy
from insync.contracts.routing import AdmittedClaimReference, RepositoryPolicy, _fields, _text
from .auth import EnvironmentTokenAuthenticator
from .delivery import DeliveryWorker
from .http_notification import HttpNotificationAdapter, is_loopback
from .http_upstream import HttpClaimContext, HttpMembership, HttpRepositoryPolicies
from .json_io import decode_object
from .ports import MembershipPort
from .service import Orchestrator
from .sqlite_store import SqliteRoutingStore
from .testing import FakeClaimContext, FakeMembership, FakeRepositoryPolicies
from .testing_delivery import SqliteTestNotificationInbox

LOGGER = logging.getLogger("insync.application")


@dataclass
class RuntimeComposition:
    core: Orchestrator
    store: SqliteRoutingStore
    membership: MembershipPort
    notification: object
    authentication: object
    policy: DeliveryPolicy
    mode: str = "development"


# Compatibility for callers of the original development-only factory.
DevelopmentRuntime = RuntimeComposition


def _load(path):
    with Path(path).open("rb") as stream:
        body = stream.read(1024 * 1024 + 1)
    if len(body) > 1024 * 1024:
        raise ValueError("Configuration exceeds size limit")
    return decode_object(body)


def build_development_runtime(config_path, *, allow_test_adapters=False, require_api_auth=True,
                              environment=None):
    if not allow_test_adapters:
        raise ValueError("Development fixtures require --allow-test-adapters")
    environment = os.environ if environment is None else environment
    path = Path(config_path).resolve()
    config = _fields(_load(path), "mode database upstream_fixture principals notification delivery_policy")
    if config["mode"] != "development":
        raise ValueError("CLI fixture composition supports development only; supply real production ports")
    resolve = lambda value: path.parent / _text(value, identifier=False)
    policy_data = config["delivery_policy"]
    if type(policy_data) is not dict or set(policy_data) != {
        "max_attempts", "base_delay_seconds", "max_delay_seconds", "lease_seconds"
    }:
        raise ValueError("Explicit complete delivery policy is required")
    policy = DeliveryPolicy(**policy_data)
    fixture = _fields(_load(resolve(config["upstream_fixture"])), "claims policies memberships")
    for field in ("claims", "policies", "memberships"):
        if type(fixture[field]) is not list or len(fixture[field]) > 1000:
            raise ValueError("Invalid development fixture")
    claims = FakeClaimContext(tuple(AdmittedClaimReference.from_dict(item) for item in fixture["claims"]))
    policies = FakeRepositoryPolicies(tuple(RepositoryPolicy.from_dict(item) for item in fixture["policies"]))
    members = []
    for entry in fixture["memberships"]:
        value = _fields(entry, "repository_id workspace_id", versioned=False)
        members.append((_text(value["repository_id"]), _text(value["workspace_id"])))
    membership = FakeMembership(members)
    authentication = EnvironmentTokenAuthenticator(config["principals"], environment=environment) if require_api_auth else None
    notification_data = config["notification"]
    if type(notification_data) is not dict:
        raise ValueError("Notification adapter configuration is required")
    if notification_data.get("type") == "test_inbox":
        _fields(notification_data, "type database", versioned=False)
        notification = SqliteTestNotificationInbox(resolve(notification_data["database"]))
    elif notification_data.get("type") == "http":
        _fields(notification_data, "type endpoint token_env timeout_seconds allow_insecure_loopback", versioned=False)
        if type(notification_data["allow_insecure_loopback"]) is not bool:
            raise ValueError("Explicit loopback transport option is required")
        notification = HttpNotificationAdapter(
            notification_data["endpoint"], environment.get(_text(notification_data["token_env"])),
            timeout_seconds=notification_data["timeout_seconds"], lease_seconds=policy.lease_seconds,
            allow_insecure_loopback=notification_data["allow_insecure_loopback"])
    else:
        raise ValueError("Select an explicit Notification adapter")
    store = SqliteRoutingStore(resolve(config["database"]), delivery_policy=policy)
    return RuntimeComposition(Orchestrator(claims, policies, membership, store),
                              store, membership, notification, authentication, policy)


def build_runtime(config_path, *, allow_test_adapters=False, require_api_auth=True, environment=None):
    """Select explicit fixture or HTTP integration composition; never guess ports."""
    path = Path(config_path).resolve()
    config = _load(path)
    if config.get("mode") == "development":
        return build_development_runtime(path, allow_test_adapters=allow_test_adapters,
                                         require_api_auth=require_api_auth, environment=environment)
    config = _fields(config, "mode database upstreams principals notification delivery_policy")
    mode = config["mode"]
    if mode not in ("integration", "production") or allow_test_adapters:
        raise ValueError("HTTP integration requires an explicit mode without test overrides")
    environment = os.environ if environment is None else environment
    policy_data = config["delivery_policy"]
    if type(policy_data) is not dict or set(policy_data) != {
        "max_attempts", "base_delay_seconds", "max_delay_seconds", "lease_seconds"
    }:
        raise ValueError("Explicit complete delivery policy is required")
    policy = DeliveryPolicy(**policy_data)
    upstreams = _fields(config["upstreams"], "shared_context policy membership", versioned=False)

    def upstream(name, adapter_type):
        options = _fields(upstreams[name], "endpoint_template token_env timeout_seconds allow_insecure_loopback",
                          versioned=False)
        if mode == "production" and options["allow_insecure_loopback"] is not False:
            raise ValueError("Production upstreams require TLS without insecure overrides")
        return adapter_type(options["endpoint_template"], environment.get(_text(options["token_env"])),
                            timeout_seconds=options["timeout_seconds"],
                            allow_insecure_loopback=options["allow_insecure_loopback"])

    claims = upstream("shared_context", HttpClaimContext)
    policies = upstream("policy", HttpRepositoryPolicies)
    membership = upstream("membership", HttpMembership)
    data = _fields(config["notification"], "type endpoint token_env timeout_seconds allow_insecure_loopback",
                   versioned=False)
    if (data["type"] != "http" or type(data["allow_insecure_loopback"]) is not bool
            or (mode == "production" and data["allow_insecure_loopback"] is not False)):
        raise ValueError("HTTP integration requires an explicit TLS Notification adapter")
    notification = HttpNotificationAdapter(
        data["endpoint"], environment.get(_text(data["token_env"])),
        timeout_seconds=data["timeout_seconds"], lease_seconds=policy.lease_seconds,
        allow_insecure_loopback=data["allow_insecure_loopback"])
    authentication = EnvironmentTokenAuthenticator(config["principals"], environment=environment) if require_api_auth else None
    store = SqliteRoutingStore(path.parent / _text(config["database"], identifier=False), delivery_policy=policy)
    return RuntimeComposition(Orchestrator(claims, policies, membership, store),
                              store, membership, notification, authentication, policy, mode)


def run_worker(runtime, *, once=False, poll_interval=1, stop=None):
    if type(poll_interval) not in (int, float) or not math.isfinite(poll_interval) or not 0 < poll_interval <= 60:
        raise ValueError("Poll interval must be between 0 and 60 seconds")
    stop = Event() if stop is None else stop
    worker = DeliveryWorker(runtime.store, runtime.notification, runtime.membership)
    try:
        while not stop.is_set():
            alert_id = worker.deliver_one()
            if alert_id is not None:
                record = runtime.store.get_delivery(alert_id)
                LOGGER.info(json.dumps({"event": "delivery.attempt", "alert_id": alert_id,
                                        "status": record.status, "attempts": record.attempts,
                                        "reason": record.last_reason}))
            if once:
                break
            if alert_id is None:
                stop.wait(poll_interval)
    except KeyboardInterrupt:
        LOGGER.info('{"event":"worker.stopped"}')
    except Exception:
        LOGGER.error('{"event":"worker.failed","reason":"inspect_durable_attempt_audit"}')
        return 1
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("serve", "worker"):
        command = commands.add_parser(name)
        command.add_argument("--config", type=Path, required=True)
        command.add_argument("--allow-test-adapters", action="store_true")
    serve = commands.choices["serve"]
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8080)
    worker = commands.choices["worker"]
    worker.add_argument("--once", action="store_true")
    worker.add_argument("--poll-interval", type=float, default=1)
    options = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        if options.command == "serve" and (not is_loopback(options.host) or not 1 <= options.port <= 65535):
            raise ValueError("CLI server requires loopback and a valid port")
        runtime = build_runtime(
            options.config, allow_test_adapters=options.allow_test_adapters,
            require_api_auth=options.command == "serve")
        if options.command == "worker":
            return run_worker(runtime, once=options.once, poll_interval=options.poll_interval)
        from .api import create_app
        import uvicorn
        application = create_app(runtime.core, runtime.store, runtime.authentication,
                                 mode=runtime.mode, allow_test_adapters=options.allow_test_adapters,
                                 extra_adapters=(runtime.notification,))
        uvicorn.run(application, host=options.host, port=options.port, access_log=False)
        return 0
    except (ValueError, TypeError, OSError, ImportError, RuntimeError, sqlite3.Error):
        print("Runtime configuration failed; check configuration, dependencies, and required environment variables.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
