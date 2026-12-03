"""Deterministic routing policy over public dependency ports."""

from datetime import datetime, timezone
from hashlib import sha256
import json
from typing import Callable, Optional
from uuid import uuid4

from insync.contracts.routing import (
    VERSION, AdmittedClaimReference, Alert, ContractError, ReasonCode,
    RepositoryPolicy, RoutingDecision, RoutingRequest, to_dict,
)
from .ports import (
    ClaimContextPort, DependencyUnavailable, IdempotencyConflict, MembershipPort,
    RepositoryPolicyPort, RoutingStore,
)


def _snapshot(value):
    """Only native JSON input, copied before validation and hashing."""
    if type(value) is dict:
        if any(type(key) is not str for key in value):
            raise ContractError()
        return {key: _snapshot(item) for key, item in value.items()}
    if type(value) is list:
        return [_snapshot(item) for item in value]
    if value is None or type(value) in (str, int, float, bool):
        return value
    raise ContractError()


def _dependency_artifact(value, expected_type):
    """Normalize malformed DTOs without swallowing adapter execution errors."""
    if type(value) is not expected_type:
        raise ContractError()
    try:
        return expected_type.from_dict(to_dict(value))
    except (TypeError, ValueError, OverflowError, RecursionError) as error:
        raise ContractError() from error


class Orchestrator:
    def __init__(self, claims: ClaimContextPort, policies: RepositoryPolicyPort,
                 membership: MembershipPort, store: RoutingStore, *,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 identifiers: Callable[[], str] = lambda: str(uuid4())):
        self.claims = claims
        self.policies = policies
        self.membership = membership
        self.store = store
        self.clock = clock
        self.identifiers = identifiers

    def route(self, payload: dict) -> RoutingDecision:
        request = None
        fingerprint = None
        try:
            snapshot = _snapshot(payload)
            canonical = json.dumps(snapshot, sort_keys=True, separators=(",", ":"),
                                   ensure_ascii=True, allow_nan=False)
            fingerprint = sha256(canonical.encode("utf-8")).hexdigest()
            request = RoutingRequest.from_dict(snapshot)
        except (ContractError, ValueError, TypeError, RecursionError) as error:
            reason = (ReasonCode.VERSION if isinstance(error, ContractError)
                      and error.reason == ReasonCode.VERSION.value else ReasonCode.INVALID)
            result = self._decision(None, fingerprint, "rejected", reason,
                                    "routing.contract", "Unsupported or malformed routing input.")
            self.store.record_unkeyed(result)
            return result

        finding, assessment = request.finding, request.risk_assessment
        try:
            return self.store.execute_once(
                finding.repository_id, finding.idempotency_key,
                assessment.idempotency_key, fingerprint,
                lambda: self._evaluate(request, fingerprint),
            )
        except IdempotencyConflict:
            result = self._decision(
                request, fingerprint, "rejected", ReasonCode.KEY_CONFLICT,
                "routing.idempotency", "Submission keys already identify different content.")
            self.store.record_unkeyed(result)
            return result

    def _evaluate(self, request: RoutingRequest, fingerprint: str) -> RoutingDecision:
        finding, assessment = request.finding, request.risk_assessment
        policy = None

        def finish(status, reason, rule, explanation, *, alerts=()):
            return self._decision(request, fingerprint, status, reason, rule,
                                  explanation, policy=policy, alerts=alerts)

        if (finding.repository_id != assessment.repository_id
                or finding.finding_id != assessment.finding_id):
            return finish("rejected", ReasonCode.SCOPE, "routing.scope",
                          "Finding and assessment do not identify the same repository and finding.")
        if not finding.claim_ids or not finding.evidence or not assessment.evidence:
            return finish("needs_more_evidence", ReasonCode.MISSING, "routing.evidence",
                          "Claim references and supporting finding/assessment evidence are required.")
        if (set(link.claim_id for link in finding.evidence) != set(finding.claim_ids)
                or not set(assessment.evidence).issubset(finding.evidence)):
            return finish("rejected", ReasonCode.CONTRADICTED, "routing.evidence",
                          "Evidence links do not cover the declared claims or assessment.")

        claim_refs = []
        try:
            for claim_id in finding.claim_ids:
                reference = self.claims.get_claim_for_analysis(finding.repository_id, claim_id)
                if reference is None:
                    return finish("needs_more_evidence", ReasonCode.UNAVAILABLE, "routing.admission",
                                  "An eligible admitted claim is unavailable from Shared Context.")
                reference = _dependency_artifact(reference, AdmittedClaimReference)
                if (reference.repository_id != finding.repository_id
                        or reference.claim_id != claim_id):
                    return finish("rejected", ReasonCode.SCOPE, "routing.admission",
                                  "Shared Context returned a claim outside the requested scope.")
                supported = set(reference.evidence_ids)
                if any(link.evidence_id not in supported for link in finding.evidence
                       if link.claim_id == claim_id):
                    return finish("rejected", ReasonCode.CONTRADICTED, "routing.evidence",
                                  "Claim-scoped evidence is absent from the admitted claim.")
                # Project only used evidence into alerts, preserving source ownership.
                used = tuple(link.evidence_id for link in finding.evidence if link.claim_id == claim_id)
                claim_refs.append(AdmittedClaimReference(
                    reference.contract_version, reference.repository_id, reference.claim_id,
                    reference.workspace_id, reference.manifest_id, reference.decision_id,
                    reference.verification_level, used))

            loaded_policy = self.policies.get_policy(finding.repository_id)
            if loaded_policy is None:
                return finish("needs_more_evidence", ReasonCode.UNAVAILABLE, "routing.policy",
                              "Explicit repository notification policy is unavailable.")
            policy = _dependency_artifact(loaded_policy, RepositoryPolicy)
            if policy.repository_id != finding.repository_id:
                return finish("rejected", ReasonCode.SCOPE, "routing.policy",
                              "Notification policy belongs to another repository.")

            if not finding.affected_workspace_ids:
                return finish("context_only", ReasonCode.NO_RECIPIENTS, "routing.relevance",
                              "No affected workspace was identified; context remains upstream.")
            if assessment.score < policy.alert_threshold:
                return finish("context_only", ReasonCode.BELOW, "routing.threshold",
                              "Risk is below repository policy; context remains upstream.")

            # Validate the whole batch before generating any alert identifier.
            for workspace_id in finding.affected_workspace_ids:
                allowed = self.membership.is_repository_member(finding.repository_id, workspace_id)
                if allowed is None:
                    return finish("needs_more_evidence", ReasonCode.UNAVAILABLE, "routing.membership",
                                  "Recipient repository membership is unavailable.")
                if type(allowed) is not bool:
                    raise ContractError()
                if not allowed:
                    return finish("rejected", ReasonCode.DENIED, "routing.membership",
                                  "An affected workspace lacks repository permission; batch rejected.")
        except DependencyUnavailable:
            return finish("needs_more_evidence", ReasonCode.UNAVAILABLE, "routing.dependencies",
                          "An authoritative dependency could not be reached; no alert was created.")
        except ContractError:
            return finish("rejected", ReasonCode.INVALID_DEPENDENCY, "routing.dependencies",
                          "A dependency returned an unsupported or malformed public artifact.")

        created_at = self._now()
        alerts = tuple(
            Alert(VERSION, self.identifiers(), self._alert_key(request, workspace_id),
                  finding.repository_id, finding.finding_id, assessment.risk_assessment_id,
                  workspace_id, tuple(claim_refs), finding.evidence, assessment.score, policy,
                  created_at, finding.summary,
                  "Conflict Analysis identifies this workspace as affected and risk meets repository policy.",
                  finding.next_step)
            for workspace_id in finding.affected_workspace_ids
        )
        return finish("alerts_created", ReasonCode.ALERT, "routing.threshold",
                      "Supported risk meets policy for the authorized affected workspaces.", alerts=alerts)

    @staticmethod
    def _alert_key(request: RoutingRequest, workspace_id: str) -> str:
        scope = (VERSION, request.finding.repository_id, request.finding.idempotency_key,
                 request.risk_assessment.idempotency_key, workspace_id)
        return sha256(json.dumps(scope, separators=(",", ":")).encode()).hexdigest()

    def _now(self) -> str:
        value = self.clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Clock must return a timezone-aware datetime")
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

    def _decision(self, request: Optional[RoutingRequest], fingerprint: Optional[str],
                  status: str, reason: ReasonCode, rule: str, explanation: str, *,
                  policy=None, alerts=()) -> RoutingDecision:
        finding = request.finding if request else None
        assessment = request.risk_assessment if request else None
        return RoutingDecision(
            VERSION, self.identifiers(), finding.repository_id if finding else None,
            finding.finding_id if finding else None,
            assessment.risk_assessment_id if assessment else None, status, self._now(),
            rule, VERSION, reason.value, explanation, fingerprint,
            (("finding:" + finding.finding_id, "risk_assessment:" + assessment.risk_assessment_id)
             if request else ()), finding.evidence if finding else (), policy, alerts,
        )
