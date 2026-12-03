"""Provisional 0.1 wire types; see agent/contracts/orchestration-routing.md."""

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from enum import Enum
import json
from typing import Any, Optional

VERSION = "0.1"


class ContractError(ValueError):
    def __init__(self, reason: str = "contract.invalid"):
        self.reason = reason
        super().__init__(reason)


class ReasonCode(str, Enum):
    INVALID = "contract.invalid"
    VERSION = "contract.unsupported_version"
    SCOPE = "routing.scope_mismatch"
    MISSING = "evidence.required"
    CONTRADICTED = "evidence.reference_mismatch"
    UNAVAILABLE = "dependency.unavailable"
    INVALID_DEPENDENCY = "dependency.invalid_response"
    DENIED = "routing.recipient_denied"
    NO_RECIPIENTS = "routing.no_affected_workspaces"
    BELOW = "routing.below_threshold"
    ALERT = "routing.threshold_met"
    KEY_CONFLICT = "submission.idempotency_conflict"


def _fields(value: Any, names: str, *, versioned: bool = True) -> dict:
    expected = set(names.split()) | ({"contract_version"} if versioned else set())
    if type(value) is not dict or set(value) != expected:
        raise ContractError()
    if versioned and value["contract_version"] != VERSION:
        raise ContractError(ReasonCode.VERSION.value)
    return value


def _text(value: Any, *, identifier: bool = True) -> str:
    limit = 128 if identifier else 1000
    if (type(value) is not str or not value.strip() or len(value) > limit
            or not value.isprintable()
            or (identifier and any(char.isspace() for char in value))):
        raise ContractError()
    return value


def _score(value: Any) -> int:
    if type(value) is not int or not 0 <= value <= 100:
        raise ContractError()
    return value


def _timestamp(value: Any) -> str:
    result = _text(value)
    try:
        parsed = datetime.fromisoformat(result.replace("Z", "+00:00"))
    except ValueError as error:
        raise ContractError() from error
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise ContractError()
    return result


def _items(value: Any, parse) -> tuple:
    if type(value) is not list or len(value) > 100:
        raise ContractError()
    result = tuple(parse(item) for item in value)
    if len(set(result)) != len(result):
        raise ContractError()
    return result


def to_dict(value) -> dict:
    """Return JSON-shaped output without leaking mutable internal containers."""
    return json.loads(json.dumps(asdict(value)))


@dataclass(frozen=True)
class EvidenceLink:
    claim_id: str
    evidence_id: str

    @classmethod
    def from_dict(cls, value):
        data = _fields(value, "claim_id evidence_id", versioned=False)
        return cls(_text(data["claim_id"]), _text(data["evidence_id"]))


@dataclass(frozen=True)
class ConflictFinding:
    contract_version: str
    finding_id: str
    idempotency_key: str
    repository_id: str
    claim_ids: tuple[str, ...]
    affected_workspace_ids: tuple[str, ...]
    evidence: tuple[EvidenceLink, ...]
    summary: str
    next_step: str

    @classmethod
    def from_dict(cls, value):
        data = _fields(value, "finding_id idempotency_key repository_id claim_ids "
                       "affected_workspace_ids evidence summary next_step")
        return cls(VERSION, _text(data["finding_id"]), _text(data["idempotency_key"]),
                   _text(data["repository_id"]), _items(data["claim_ids"], _text),
                   _items(data["affected_workspace_ids"], _text),
                   _items(data["evidence"], EvidenceLink.from_dict),
                   _text(data["summary"], identifier=False),
                   _text(data["next_step"], identifier=False))


@dataclass(frozen=True)
class RiskAssessment:
    contract_version: str
    risk_assessment_id: str
    idempotency_key: str
    repository_id: str
    finding_id: str
    score: int
    evidence: tuple[EvidenceLink, ...]

    @classmethod
    def from_dict(cls, value):
        data = _fields(value, "risk_assessment_id idempotency_key repository_id "
                       "finding_id score evidence")
        return cls(VERSION, _text(data["risk_assessment_id"]),
                   _text(data["idempotency_key"]), _text(data["repository_id"]),
                   _text(data["finding_id"]), _score(data["score"]),
                   _items(data["evidence"], EvidenceLink.from_dict))


@dataclass(frozen=True)
class RoutingRequest:
    contract_version: str
    finding: ConflictFinding
    risk_assessment: RiskAssessment

    @classmethod
    def from_dict(cls, value):
        data = _fields(value, "finding risk_assessment")
        return cls(VERSION, ConflictFinding.from_dict(data["finding"]),
                   RiskAssessment.from_dict(data["risk_assessment"]))


@dataclass(frozen=True)
class RepositoryPolicy:
    contract_version: str
    policy_id: str
    revision: str
    repository_id: str
    alert_threshold: int

    @classmethod
    def from_dict(cls, value):
        data = _fields(value, "policy_id revision repository_id alert_threshold")
        return cls(VERSION, _text(data["policy_id"]), _text(data["revision"]),
                   _text(data["repository_id"]), _score(data["alert_threshold"]))


@dataclass(frozen=True)
class AdmittedClaimReference:
    """Trusted eligible-claim lookup projection; never constructed from intake."""

    contract_version: str
    repository_id: str
    claim_id: str
    workspace_id: str
    manifest_id: str
    decision_id: str
    verification_level: str
    evidence_ids: tuple[str, ...]

    @classmethod
    def from_dict(cls, value):
        data = _fields(value, "repository_id claim_id workspace_id manifest_id "
                       "decision_id verification_level evidence_ids")
        if data["verification_level"] not in ("local", "shared_branch", "mainline"):
            raise ContractError()
        return cls(VERSION, _text(data["repository_id"]), _text(data["claim_id"]),
                   _text(data["workspace_id"]), _text(data["manifest_id"]),
                   _text(data["decision_id"]), data["verification_level"],
                   _items(data["evidence_ids"], _text))


@dataclass(frozen=True)
class Alert:
    contract_version: str
    alert_id: str
    idempotency_key: str
    repository_id: str
    finding_id: str
    risk_assessment_id: str
    recipient_workspace_id: str
    claim_refs: tuple[AdmittedClaimReference, ...]
    evidence: tuple[EvidenceLink, ...]
    score: int
    policy: RepositoryPolicy
    created_at: str
    summary: str
    recipient_reason: str
    next_step: str

    @classmethod
    def from_dict(cls, value):
        data = _fields(value, "alert_id idempotency_key repository_id finding_id "
                       "risk_assessment_id recipient_workspace_id claim_refs evidence "
                       "score policy created_at summary recipient_reason next_step")
        result = cls(
            VERSION, _text(data["alert_id"]), _text(data["idempotency_key"]),
            _text(data["repository_id"]), _text(data["finding_id"]),
            _text(data["risk_assessment_id"]), _text(data["recipient_workspace_id"]),
            _items(data["claim_refs"], AdmittedClaimReference.from_dict),
            _items(data["evidence"], EvidenceLink.from_dict), _score(data["score"]),
            RepositoryPolicy.from_dict(data["policy"]), _timestamp(data["created_at"]),
            _text(data["summary"], identifier=False),
            _text(data["recipient_reason"], identifier=False),
            _text(data["next_step"], identifier=False))
        claims = {claim.claim_id: claim for claim in result.claim_refs}
        if (not claims or len(claims) != len(result.claim_refs) or not result.evidence
                or result.policy.repository_id != result.repository_id
                or result.score < result.policy.alert_threshold
                or any(claim.repository_id != result.repository_id for claim in result.claim_refs)
                or any(link.claim_id not in claims
                       or link.evidence_id not in claims[link.claim_id].evidence_ids
                       for link in result.evidence)):
            raise ContractError()
        return result


@dataclass(frozen=True)
class RoutingDecision:
    contract_version: str
    decision_id: str
    repository_id: Optional[str]
    finding_id: Optional[str]
    risk_assessment_id: Optional[str]
    status: str
    decided_at: str
    rule_id: str
    rule_version: str
    reason_code: str
    explanation: str
    input_digest: Optional[str]
    input_refs: tuple[str, ...]
    evidence: tuple[EvidenceLink, ...]
    policy: Optional[RepositoryPolicy]
    alerts: tuple[Alert, ...]

    @classmethod
    def from_dict(cls, value):
        data = _fields(value, "decision_id repository_id finding_id risk_assessment_id "
                       "status decided_at rule_id rule_version reason_code explanation "
                       "input_digest input_refs evidence policy alerts")
        if (data["status"] not in ("alerts_created", "context_only", "needs_more_evidence", "rejected")
                or data["rule_version"] != VERSION
                or data["reason_code"] not in tuple(reason.value for reason in ReasonCode)):
            raise ContractError()
        optional = lambda item: None if item is None else _text(item)
        result = cls(
            VERSION, _text(data["decision_id"]), optional(data["repository_id"]),
            optional(data["finding_id"]), optional(data["risk_assessment_id"]),
            data["status"], _timestamp(data["decided_at"]), _text(data["rule_id"]), VERSION,
            data["reason_code"], _text(data["explanation"], identifier=False),
            optional(data["input_digest"]), _items(data["input_refs"], _text),
            _items(data["evidence"], EvidenceLink.from_dict),
            None if data["policy"] is None else RepositoryPolicy.from_dict(data["policy"]),
            _items(data["alerts"], Alert.from_dict))
        if ((result.status == "alerts_created") != bool(result.alerts)
                or any(alert.repository_id != result.repository_id
                       or alert.finding_id != result.finding_id
                       or alert.risk_assessment_id != result.risk_assessment_id
                       or alert.policy != result.policy for alert in result.alerts)):
            raise ContractError()
        return result
