"""FastAPI adapter. Import only when the optional runtime dependencies exist."""

from datetime import datetime, timezone
import json
import logging
import sqlite3
from time import monotonic
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from insync.contracts.routing import ContractError, ReasonCode, RoutingRequest, _text, to_dict
from .json_io import decode_object
from .ports import IdempotencyConflict

LOGGER = logging.getLogger("insync.application")
MAX_BODY_BYTES = 1024 * 1024
PREFIX = "/v1/repositories/{repository_id}"


def create_app(core, store, authentication, *, mode="production", allow_test_adapters=False,
               clock=lambda: datetime.now(timezone.utc), extra_adapters=()):
    if mode not in ("production", "integration", "development"):
        raise ValueError("Explicit supported application mode is required")
    adapters = (core.claims, core.policies, core.membership, store, authentication, *extra_adapters)
    has_tests = any(getattr(adapter, "test_only", False) for adapter in adapters)
    if has_tests and (mode != "development" or not allow_test_adapters):
        raise ValueError("Test adapters require explicit development opt-in")
    if core.store is not store or getattr(store, "durable", False) is not True:
        raise ValueError("API requires the Orchestrator's durable store")
    app = FastAPI(title="InSync Orchestration", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.orchestration_mode = mode

    @app.middleware("http")
    async def request_boundary(request, call_next):
        request_id, started = str(uuid4()), monotonic()
        try:
            response = await call_next(request)
        except sqlite3.OperationalError:
            response = JSONResponse({"detail": "Storage temporarily unavailable"}, 503,
                                    headers={"Retry-After": "1"})
        except Exception:
            response = JSONResponse({"detail": "Application request failed"}, 500)
        response.headers["X-Request-ID"] = request_id
        response.headers["Cache-Control"] = "no-store"
        route = request.scope.get("route")
        LOGGER.info(json.dumps({
            "event": "api.request", "request_id": request_id, "method": request.method,
            "route": getattr(route, "path", "unmatched"), "status": response.status_code,
            "duration_ms": round((monotonic() - started) * 1000, 3),
        }))
        return response

    def authorize(request, repository_id, permission):
        headers = request.headers.getlist("authorization")
        pieces = headers[0].split() if len(headers) == 1 else ()
        principal = (authentication.authenticate(pieces[1])
                     if len(pieces) == 2 and pieces[0].lower() == "bearer" else None)
        if principal is None:
            raise HTTPException(401, "Authentication required", headers={"WWW-Authenticate": "Bearer"})
        if repository_id not in principal.repositories or permission not in principal.permissions:
            raise HTTPException(403, "Repository permission required")
        return principal

    async def body(request):
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            raise HTTPException(415, "JSON content required")
        result = bytearray()
        async for chunk in request.stream():
            if len(result) + len(chunk) > MAX_BODY_BYTES:
                raise HTTPException(413, "Request body exceeds configured limit")
            result.extend(chunk)
        try:
            return decode_object(bytes(result))
        except ValueError:
            raise HTTPException(400, "Invalid JSON object") from None

    def pagination(request, *, allow_status=False):
        allowed = {"limit", "offset"} | ({"status"} if allow_status else set())
        if (set(request.query_params) - allowed
                or any(len(request.query_params.getlist(key)) != 1 for key in request.query_params)):
            raise HTTPException(422, "Invalid query parameters")
        try:
            limit = int(request.query_params.get("limit", "50"))
            offset = int(request.query_params.get("offset", "0"))
            if not 1 <= limit <= 100 or not 0 <= offset <= 2 ** 63 - 1:
                raise ValueError()
        except ValueError:
            raise HTTPException(422, "Invalid pagination") from None
        status = request.query_params.get("status")
        if status is not None and status not in ("pending", "in_flight", "accepted", "failed", "blocked"):
            raise HTTPException(422, "Invalid delivery state")
        return limit, offset, status

    def scoped_delivery(repository_id, alert_id):
        record = store.get_delivery(alert_id)
        if record is None or record.repository_id != repository_id:
            raise HTTPException(404, "Delivery not found")
        return record

    @app.get("/healthz")
    def health():
        return {"status": "ok", "mode": mode, "test_adapters": has_tests}

    @app.post(PREFIX + "/routing-decisions")
    async def submit(repository_id: str, request: Request):
        principal = authorize(request, repository_id, "routing:submit")
        payload = await body(request)
        try:
            parsed = RoutingRequest.from_dict(payload)
        except ContractError:
            raise HTTPException(422, "Unsupported routing contract") from None
        if (parsed.finding.repository_id != repository_id
                or parsed.risk_assessment.repository_id != repository_id):
            raise HTTPException(403, "Routing payload repository mismatch")
        decision = await run_in_threadpool(core.route, payload)
        receipt = await run_in_threadpool(store.record_api_receipt,
                                         repository_id, principal.subject_id, decision.decision_id, clock())
        code = 409 if decision.reason_code == ReasonCode.KEY_CONFLICT.value else 200
        return JSONResponse({"decision": to_dict(decision), "receipt": receipt}, code)

    @app.get(PREFIX + "/routing-decisions/{decision_id}")
    def get_decision(repository_id: str, decision_id: str, request: Request):
        authorize(request, repository_id, "routing:read")
        result = store.get_decision(repository_id, decision_id)
        if result is None:
            raise HTTPException(404, "Routing decision not found")
        return to_dict(result)

    @app.get(PREFIX + "/deliveries")
    def deliveries(repository_id: str, request: Request):
        authorize(request, repository_id, "delivery:read")
        limit, offset, status = pagination(request, allow_status=True)
        rows = store.list_deliveries(repository_id=repository_id, status=status, limit=limit, offset=offset)
        return {"items": [to_dict(row) for row in rows], "limit": limit, "offset": offset}

    @app.get(PREFIX + "/deliveries/{alert_id}")
    def delivery(repository_id: str, alert_id: str, request: Request):
        authorize(request, repository_id, "delivery:read")
        return to_dict(scoped_delivery(repository_id, alert_id))

    @app.get(PREFIX + "/deliveries/{alert_id}/attempts")
    def attempts(repository_id: str, alert_id: str, request: Request):
        authorize(request, repository_id, "delivery:read")
        scoped_delivery(repository_id, alert_id)
        limit, offset, _ = pagination(request)
        return {"items": store.list_attempts(alert_id, limit=limit, offset=offset), "limit": limit, "offset": offset}

    @app.get(PREFIX + "/deliveries/{alert_id}/operator-actions")
    def actions(repository_id: str, alert_id: str, request: Request):
        authorize(request, repository_id, "delivery:read")
        scoped_delivery(repository_id, alert_id)
        limit, offset, _ = pagination(request)
        return {"items": store.list_operator_actions(alert_id, limit=limit, offset=offset),
                "limit": limit, "offset": offset}

    @app.post(PREFIX + "/deliveries/{alert_id}/retry")
    async def retry(repository_id: str, alert_id: str, request: Request):
        principal = authorize(request, repository_id, "delivery:retry")
        keys = request.headers.getlist("idempotency-key")
        try:
            if len(keys) != 1:
                raise ValueError()
            key = _text(keys[0])
        except ValueError:
            raise HTTPException(422, "One valid Idempotency-Key is required") from None
        payload = await body(request)
        try:
            if set(payload) != {"reason", "additional_attempts"}:
                raise ValueError()
            reason = _text(payload["reason"], identifier=False)
            budget = payload["additional_attempts"]
            if type(budget) is not int or not 1 <= budget <= 1000:
                raise ValueError()
        except ValueError:
            raise HTTPException(422, "Invalid retry command") from None
        await run_in_threadpool(scoped_delivery, repository_id, alert_id)
        try:
            action = await run_in_threadpool(
                store.retry_failed, alert_id, reason=reason, additional_attempts=budget,
                now=clock(), actor_id=principal.subject_id, request_key=key)
        except IdempotencyConflict:
            raise HTTPException(409, "Retry request key already identifies different content") from None
        except ValueError:
            raise HTTPException(409, "Delivery cannot be retried in its current state") from None
        record = await run_in_threadpool(scoped_delivery, repository_id, alert_id)
        return {"action": action, "delivery": to_dict(record)}

    return app
