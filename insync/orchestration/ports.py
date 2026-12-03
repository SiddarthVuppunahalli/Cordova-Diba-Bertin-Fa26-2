"""Named boundaries; no neighboring vertical internals or framework types."""

from typing import Callable, Optional, Protocol
from datetime import datetime

from insync.contracts.delivery import DeliveryLease, NotificationReceipt

from insync.contracts.routing import (
    AdmittedClaimReference, Alert, RepositoryPolicy, RoutingDecision,
)


class DependencyUnavailable(RuntimeError):
    """An adapter could not obtain an authoritative dependency result."""


class IdempotencyConflict(ValueError):
    """Producer submission keys were reused with different content."""


class InvalidNotificationReceipt(ValueError):
    """A transport received an unusable receipt; no durable ACK can be inferred."""


class ClaimContextPort(Protocol):
    def get_claim_for_analysis(self, repository_id: str,
                               claim_id: str) -> Optional[AdmittedClaimReference]: ...


class RepositoryPolicyPort(Protocol):
    def get_policy(self, repository_id: str) -> Optional[RepositoryPolicy]: ...


class MembershipPort(Protocol):
    def is_repository_member(self, repository_id: str,
                             workspace_id: str) -> Optional[bool]: ...


class RoutingStore(Protocol):
    def execute_once(self, repository_id: str, finding_key: str,
                     assessment_key: str, fingerprint: str,
                     build: Callable[[], RoutingDecision]) -> RoutingDecision:
        """Atomically retain one decision plus its complete alert batch.

        Same keys/digest return the original result. Different digest raises
        IdempotencyConflict. A failed build must leave no partial record.
        A durable adapter must persist before an integrated ACK is possible.
        """
        ...

    def record_unkeyed(self, decision: RoutingDecision) -> None:
        """Record invalid-input/key-conflict audits without replacing keyed state."""
        ...


class NotificationPort(Protocol):
    def accept(self, alert: Alert) -> NotificationReceipt:
        """Durably accept idempotently; this is not channel delivery or human ACK."""
        ...


class DeliveryStore(Protocol):
    def claim_next(self, now: datetime) -> Optional[DeliveryLease]: ...

    def accept(self, lease: DeliveryLease, receipt: NotificationReceipt, now: datetime) -> bool:
        """True only when the current unexpired lease was finalized."""
        ...

    def fail(self, lease: DeliveryLease, reason: str, now: datetime, *, blocked: bool = False) -> bool: ...
