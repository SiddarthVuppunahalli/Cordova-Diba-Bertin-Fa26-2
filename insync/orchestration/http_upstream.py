"""Real HTTP implementations of upstream ports; no local authority or cache."""

from http.client import HTTPException
import math
import re
from string import Formatter
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from insync.contracts.routing import (
    AdmittedClaimReference, ContractError, RepositoryPolicy, _fields, _text,
)
from .auth import valid_token
from .http_notification import is_loopback
from .json_io import decode_object
from .ports import DependencyUnavailable


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


class _Lookup:
    def __init__(self, endpoint_template, bearer_token, fields, *, timeout_seconds=5,
                 allow_insecure_loopback=False, max_response_bytes=65536):
        if (type(endpoint_template) is not str or not endpoint_template.isascii()
                or not endpoint_template.isprintable()
                or any(char.isspace() for char in endpoint_template)):
            raise ValueError("Invalid upstream endpoint template")
        try:
            parts = tuple(Formatter().parse(endpoint_template))
            names = [field for _, field, _, _ in parts if field is not None]
            if (set(names) != set(fields) or len(names) != len(fields)
                    or any(spec or conversion for _, _, spec, conversion in parts)):
                raise ValueError()
            original = urlsplit(endpoint_template)
            if "{" in original.netloc or "}" in original.netloc:
                raise ValueError()
            for field in fields:
                if not re.search(r"(?:^|/)\{" + field + r"\}(?:/|$)", original.path):
                    raise ValueError()
            sample = urlsplit(endpoint_template.format(**dict.fromkeys(fields, "identifier")))
            port = sample.port
        except (ValueError, KeyError, IndexError):
            raise ValueError("Invalid upstream endpoint template") from None
        if (not sample.hostname or sample.username is not None or sample.password is not None
                or sample.query or sample.fragment or port == 0
                or type(allow_insecure_loopback) is not bool
                or (sample.scheme != "https" and not (
                    sample.scheme == "http" and allow_insecure_loopback and is_loopback(sample.hostname)))):
            raise ValueError("Upstream requires TLS or explicit loopback integration HTTP")
        if (type(timeout_seconds) not in (int, float) or not math.isfinite(timeout_seconds)
                or timeout_seconds <= 0 or type(max_response_bytes) is not int or max_response_bytes <= 0):
            raise ValueError("Invalid upstream timeout/response limit")
        if not valid_token(bearer_token):
            raise ValueError("Missing or invalid upstream service credential")
        self._template = endpoint_template
        self._token = bearer_token
        self.timeout_seconds = timeout_seconds
        self.max_response_bytes = max_response_bytes
        self._opener = build_opener(ProxyHandler({}), _NoRedirect())

    def read(self, **identifiers):
        values = {}
        for key, value in identifiers.items():
            value = _text(value)
            if value in (".", ".."):
                raise ContractError()
            values[key] = quote(value, safe="")
        request = Request(self._template.format(**values), method="GET", headers={
            "Accept": "application/json", "Authorization": "Bearer " + self._token,
        })
        try:
            with self._opener.open(request, timeout=self.timeout_seconds) as response:
                if response.status != 200:
                    raise ContractError()
                content_type = response.headers.get_content_type()
                result = response.read(self.max_response_bytes + 1)
        except HTTPError as error:
            code = error.code
            error.close()
            if code == 404:
                return None
            raise DependencyUnavailable("Upstream lookup unavailable") from None
        except (URLError, TimeoutError, OSError, HTTPException):
            raise DependencyUnavailable("Upstream lookup unavailable") from None
        if content_type != "application/json" or len(result) > self.max_response_bytes:
            raise ContractError()
        try:
            return decode_object(result)
        except ValueError:
            raise ContractError() from None


class HttpClaimContext:
    def __init__(self, endpoint_template, bearer_token, **options):
        self._lookup = _Lookup(endpoint_template, bearer_token, ("repository_id", "claim_id"), **options)

    def get_claim_for_analysis(self, repository_id, claim_id):
        data = self._lookup.read(repository_id=repository_id, claim_id=claim_id)
        if data is None:
            return None
        result = AdmittedClaimReference.from_dict(data)
        if result.repository_id != repository_id or result.claim_id != claim_id:
            raise ContractError()
        return result


class HttpRepositoryPolicies:
    def __init__(self, endpoint_template, bearer_token, **options):
        self._lookup = _Lookup(endpoint_template, bearer_token, ("repository_id",), **options)

    def get_policy(self, repository_id):
        data = self._lookup.read(repository_id=repository_id)
        if data is None:
            return None
        result = RepositoryPolicy.from_dict(data)
        if result.repository_id != repository_id:
            raise ContractError()
        return result


class HttpMembership:
    def __init__(self, endpoint_template, bearer_token, **options):
        self._lookup = _Lookup(endpoint_template, bearer_token, ("repository_id", "workspace_id"), **options)

    def is_repository_member(self, repository_id, workspace_id):
        data = self._lookup.read(repository_id=repository_id, workspace_id=workspace_id)
        if data is None:
            return None
        data = _fields(data, "repository_id workspace_id is_member")
        if (data["repository_id"] != repository_id or data["workspace_id"] != workspace_id
                or type(data["is_member"]) is not bool):
            raise ContractError()
        return data["is_member"]
