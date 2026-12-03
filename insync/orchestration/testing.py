"""EXPLICIT TEST/DEMO DOUBLES. Non-durable; not production infrastructure.

No default memberships, policies, or admitted claims: absent fixtures fail closed.
"""

from threading import Lock

from .ports import IdempotencyConflict


class InMemoryRoutingStore:
    """Atomic within one process only; makes no durable-receipt acknowledgement."""

    durable = False
    test_only = True

    def __init__(self):
        self._entries = {}
        self._decisions = []
        self._lock = Lock()

    def execute_once(self, repository_id, finding_key, assessment_key, fingerprint, build):
        key = (repository_id, finding_key, assessment_key)
        with self._lock:
            if key in self._entries:
                saved_fingerprint, result = self._entries[key]
                if fingerprint != saved_fingerprint:
                    raise IdempotencyConflict()
                return result
            result = build()
            self._entries[key] = (fingerprint, result)
            self._decisions.append(result)
            return result

    def record_unkeyed(self, decision):
        with self._lock:
            self._decisions.append(decision)

    @property
    def decisions(self):
        with self._lock:
            return tuple(self._decisions)


class FakeClaimContext:
    test_only = True

    def __init__(self, claims=()):
        self.claims = {(claim.repository_id, claim.claim_id): claim for claim in claims}

    def get_claim_for_analysis(self, repository_id, claim_id):
        return self.claims.get((repository_id, claim_id))


class FakeRepositoryPolicies:
    test_only = True

    def __init__(self, policies=()):
        self.policies = {policy.repository_id: policy for policy in policies}

    def get_policy(self, repository_id):
        return self.policies.get(repository_id)


class FakeMembership:
    test_only = True

    def __init__(self, memberships=()):
        self.memberships = set(memberships)

    def is_repository_member(self, repository_id, workspace_id):
        return (repository_id, workspace_id) in self.memberships
