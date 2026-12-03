"""Explicit loopback DEMO ONLY. Never installed by the normal app factory."""

from copy import deepcopy
from datetime import datetime, timezone
from hmac import compare_digest
from pathlib import Path
from threading import RLock
from urllib.parse import urlsplit

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from insync.contracts.routing import to_dict
from .auth import valid_token
from .delivery import DeliveryWorker
from .http_notification import is_loopback
from .json_io import decode_object

ASSETS = Path(__file__).with_name("dashboard")
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'none'")


class DemoDashboardController:
    test_only = True

    def __init__(self, runtime, stub_state, api_token, candidate):
        if runtime.mode != "integration" or getattr(stub_state, "test_only", False) is not True:
            raise ValueError("Dashboard controls require explicit local HTTP contract stubs")
        if not valid_token(api_token):
            raise ValueError("A dedicated ephemeral demo credential is required")
        self.runtime, self.stub_state = runtime, stub_state
        self.api_token = api_token
        self.candidate = deepcopy(candidate)
        self.repository_id = candidate["finding"]["repository_id"]
        self.lock = RLock()

    def controls(self):
        state = self.stub_state
        return {"membership": "unknown" if state.membership_status == 404 else (
                    "member" if state.is_member else "revoked"),
                "evidence": "available" if state.claim_status == 200 else "missing",
                "notification": "online" if state.notification_status == 200 else "offline",
                "threshold": state.policy["alert_threshold"]}

    def change_controls(self, data):
        if (set(data) != {"membership", "evidence", "notification", "threshold"}
                or data["membership"] not in ("member", "revoked", "unknown")
                or data["evidence"] not in ("available", "missing")
                or data["notification"] not in ("online", "offline")
                or type(data["threshold"]) is not int or not 0 <= data["threshold"] <= 100):
            raise ValueError("Invalid simulation controls")
        with self.lock:
            state = self.stub_state
            state.membership_status = 404 if data["membership"] == "unknown" else 200
            state.is_member = data["membership"] != "revoked"
            state.claim_status = 200 if data["evidence"] == "available" else 404
            state.notification_status = 200 if data["notification"] == "online" else 503
            state.policy["alert_threshold"] = data["threshold"]
            return self.controls()

    def snapshot(self):
        with self.lock:
            decisions = [row for row in self.runtime.store.decisions if row.repository_id == self.repository_id]
            deliveries = self.runtime.store.list_deliveries(repository_id=self.repository_id)
            return {
                "demo": True, "repository_id": self.repository_id, "controls": self.controls(),
                "decisions": [to_dict(row) for row in reversed(decisions[-20:])],
                "counts": {"decisions": len(decisions),
                           "queued": sum(row.status in ("pending", "in_flight") for row in deliveries),
                           "accepted": sum(row.status == "accepted" for row in deliveries),
                           "attention": sum(row.status in ("blocked", "failed") or (
                               row.status == "pending" and row.attempts > 0) for row in deliveries)},
                "consumer_receipts": len(self.stub_state.inbox.receipts),
                "delivery_total": len(deliveries),
                "recent_calls": [{"method": method, "path": path} for method, path in self.stub_state.calls[-12:]],
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }

    def process_one(self):
        with self.lock:
            worker = DeliveryWorker(self.runtime.store, self.runtime.notification, self.runtime.membership)
            alert_id = worker.deliver_one()
            return {"processed_alert_id": alert_id,
                    "delivery": to_dict(self.runtime.store.get_delivery(alert_id)) if alert_id else None}


def install_demo_dashboard(app, controller, *, origin, allow_demo_controls=False):
    parsed = urlsplit(origin)
    if (allow_demo_controls is not True or getattr(controller, "test_only", False) is not True
            or getattr(app.state, "orchestration_mode", None) != "integration"
            or controller.runtime.mode != "integration" or parsed.scheme != "http"
            or not is_loopback(parsed.hostname) or parsed.path or parsed.query or parsed.fragment
            or parsed.username is not None or parsed.password is not None):
        raise ValueError("Demo routes require explicit loopback integration composition")

    def guard(request, *, custom_header=False, authenticated=False):
        if (request.headers.get("host") != parsed.netloc or request.client is None
                or not is_loopback(request.client.host)
                or (request.headers.get("origin") is not None and request.headers["origin"] != origin)):
            raise HTTPException(403, "Local demo origin required")
        if custom_header and request.headers.get("x-insync-demo") != "1":
            raise HTTPException(403, "Local demo header required")
        if authenticated:
            value = request.headers.get("authorization", "")
            if not compare_digest(value.encode(), ("Bearer " + controller.api_token).encode()):
                raise HTTPException(401, "Demo authentication required")

    async def demo_body(request):
        if request.headers.get("content-type", "").split(";", 1)[0].strip() != "application/json":
            raise HTTPException(415, "JSON content required")
        result = bytearray()
        async for chunk in request.stream():
            if len(result) + len(chunk) > 8192:
                raise HTTPException(413, "Demo command exceeds limit")
            result.extend(chunk)
        try:
            return decode_object(bytes(result))
        except ValueError:
            raise HTTPException(400, "Invalid demo command") from None

    @app.middleware("http")
    async def demo_headers(request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.get("/dashboard", include_in_schema=False)
    def dashboard(request: Request):
        guard(request)
        return FileResponse(ASSETS / "index.html", media_type="text/html")

    @app.get("/dashboard/assets/{asset}", include_in_schema=False)
    def asset(asset: str, request: Request):
        guard(request)
        types = {"dashboard.css": "text/css", "dashboard.js": "application/javascript"}
        if asset not in types:
            raise HTTPException(404, "Asset not found")
        return FileResponse(ASSETS / asset, media_type=types[asset])

    @app.get("/demo/session", include_in_schema=False)
    def session(request: Request):
        guard(request, custom_header=True)
        return {"demo": True, "api_token": controller.api_token,
                "repository_id": controller.repository_id, "candidate": deepcopy(controller.candidate)}

    @app.get("/demo/state", include_in_schema=False)
    def state(request: Request):
        guard(request, custom_header=True, authenticated=True)
        return controller.snapshot()

    @app.post("/demo/controls", include_in_schema=False)
    async def controls(request: Request):
        guard(request, custom_header=True, authenticated=True)
        data = await demo_body(request)
        try:
            return await run_in_threadpool(controller.change_controls, data)
        except ValueError:
            raise HTTPException(422, "Invalid simulation controls") from None

    @app.post("/demo/worker", include_in_schema=False)
    async def worker(request: Request):
        guard(request, custom_header=True, authenticated=True)
        if await demo_body(request) != {}:
            raise HTTPException(422, "Worker command must be empty")
        return await run_in_threadpool(controller.process_one)
