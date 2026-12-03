"""Configured HTTP transport, with no implicit endpoint, redirects, or proxies."""

import ipaddress
from http.client import HTTPException
import json
import math
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from insync.contracts.delivery import NotificationReceipt
from insync.contracts.routing import Alert, to_dict
from .auth import valid_token
from .json_io import decode_object
from .ports import DependencyUnavailable, InvalidNotificationReceipt


def is_loopback(host):
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


class HttpNotificationAdapter:
    def __init__(self, endpoint, bearer_token, *, timeout_seconds=5,
                 lease_seconds=60, allow_insecure_loopback=False, max_response_bytes=65536):
        if type(endpoint) is not str or any(char.isspace() for char in endpoint):
            raise ValueError("Invalid Notification endpoint")
        try:
            parsed = urlsplit(endpoint)
            port = parsed.port
        except ValueError as error:
            raise ValueError("Invalid Notification endpoint") from error
        if (not parsed.hostname or parsed.username is not None or parsed.password is not None
                or parsed.query or parsed.fragment or port == 0
                or (parsed.scheme != "https" and not (
                    parsed.scheme == "http" and allow_insecure_loopback and is_loopback(parsed.hostname)))):
            raise ValueError("Notification requires TLS or explicit loopback development HTTP")
        if (type(timeout_seconds) not in (int, float) or not math.isfinite(timeout_seconds)
                or not 0 < timeout_seconds < lease_seconds
                or type(max_response_bytes) is not int or max_response_bytes <= 0):
            raise ValueError("Notification timeout/response limit is invalid")
        if not valid_token(bearer_token):
            raise ValueError("Missing or invalid Notification service credential")
        self._endpoint = endpoint
        self._token = bearer_token
        self.timeout_seconds = timeout_seconds
        self.max_response_bytes = max_response_bytes
        self._opener = build_opener(ProxyHandler({}), _NoRedirect())

    def accept(self, alert):
        validated = Alert.from_dict(to_dict(alert))
        body = json.dumps(to_dict(validated), separators=(",", ":"), allow_nan=False).encode("utf-8")
        request = Request(self._endpoint, data=body, method="POST", headers={
            "Content-Type": "application/json", "Accept": "application/json",
            "Authorization": "Bearer " + self._token,
            "Idempotency-Key": validated.idempotency_key,
        })
        try:
            with self._opener.open(request, timeout=self.timeout_seconds) as response:
                content_type = response.headers.get_content_type()
                result = response.read(self.max_response_bytes + 1)
        except HTTPError as error:
            error.close()
            raise DependencyUnavailable("Notification request was not accepted") from None
        except (URLError, TimeoutError, OSError, HTTPException):
            raise DependencyUnavailable("Notification transport unavailable") from None
        if content_type != "application/json" or len(result) > self.max_response_bytes:
            raise InvalidNotificationReceipt("Invalid Notification receipt")
        try:
            receipt = NotificationReceipt.from_dict(decode_object(result))
        except (TypeError, ValueError, RecursionError):
            raise InvalidNotificationReceipt("Invalid Notification receipt") from None
        if (receipt.repository_id != validated.repository_id or receipt.alert_id != validated.alert_id
                or receipt.idempotency_key != validated.idempotency_key):
            raise InvalidNotificationReceipt("Notification receipt scope mismatch")
        return receipt
