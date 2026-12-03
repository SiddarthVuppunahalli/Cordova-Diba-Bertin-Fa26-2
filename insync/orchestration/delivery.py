"""One bounded outbox attempt per poll, with explicit durable receipt semantics."""

from datetime import datetime, timezone

from insync.contracts.delivery import NotificationReceipt
from insync.contracts.routing import ContractError, to_dict
from .ports import (DeliveryStore, DependencyUnavailable, InvalidNotificationReceipt,
                    MembershipPort, NotificationPort)


class DeliveryWorker:
    def __init__(self, store: DeliveryStore, notification: NotificationPort,
                 membership: MembershipPort, *, clock=lambda: datetime.now(timezone.utc)):
        self.store = store
        self.notification = notification
        self.membership = membership
        self.clock = clock

    def deliver_one(self):
        """Return claimed alert ID, or None when nothing is due.

        Inspect the durable DeliveryRecord for state, not this return value.
        An expired sender cannot finalize; receiver dedupe handles ACK loss.
        """
        lease = self.store.claim_next(self.clock())
        if lease is None:
            return None
        obtained, permitted = self._call_dependency(lease, lambda:
            self.membership.is_repository_member(
                lease.alert.repository_id, lease.alert.recipient_workspace_id))
        if not obtained:
            return lease.alert.alert_id
        if permitted is False:
            self.store.fail(lease, "delivery.recipient_denied", self.clock(), blocked=True)
            return lease.alert.alert_id
        if permitted is not True:
            self.store.fail(lease, "delivery.membership_unavailable", self.clock())
            return lease.alert.alert_id
        obtained, response = self._call_dependency(lease, lambda: self.notification.accept(lease.alert))
        if not obtained:
            return lease.alert.alert_id

        try:
            if type(response) is not NotificationReceipt:
                raise ContractError()
            receipt = NotificationReceipt.from_dict(to_dict(response))
            if (receipt.repository_id != lease.alert.repository_id
                    or receipt.alert_id != lease.alert.alert_id
                    or receipt.idempotency_key != lease.alert.idempotency_key):
                raise ContractError()
        except (ContractError, TypeError, ValueError, OverflowError, RecursionError):
            self.store.fail(lease, "delivery.invalid_receipt", self.clock())
            return lease.alert.alert_id
        self.store.accept(lease, receipt, self.clock())
        return lease.alert.alert_id

    def _call_dependency(self, lease, operation):
        # Storage failures propagate without being relabeled as dependency faults.
        try:
            return True, operation()
        except ContractError:
            self.store.fail(lease, "delivery.invalid_dependency", self.clock())
            return False, None
        except InvalidNotificationReceipt:
            self.store.fail(lease, "delivery.invalid_receipt", self.clock())
            return False, None
        except DependencyUnavailable:
            self.store.fail(lease, "delivery.dependency_unavailable", self.clock())
            return False, None
        except Exception:
            self.store.fail(lease, "delivery.adapter_error", self.clock())
            raise
