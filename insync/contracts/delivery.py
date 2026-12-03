"""Provisional durable handoff DTOs; independent of SQLite or transport."""

from dataclasses import dataclass
from typing import Optional

from .routing import Alert, ContractError, VERSION, _fields, _text, _timestamp


@dataclass(frozen=True)
class DeliveryPolicy:
    max_attempts: int = 5
    base_delay_seconds: int = 5
    max_delay_seconds: int = 300
    lease_seconds: int = 60

    def __post_init__(self):
        values = (self.max_attempts, self.base_delay_seconds,
                  self.max_delay_seconds, self.lease_seconds)
        if (any(type(value) is not int or value <= 0 for value in values)
                or self.max_attempts > 1000
                or self.base_delay_seconds > self.max_delay_seconds):
            raise ValueError("Invalid delivery policy")

    def delay_after(self, attempt: int) -> int:
        return min(self.max_delay_seconds,
                   self.base_delay_seconds * (2 ** min(attempt - 1, self.max_delay_seconds.bit_length())))


@dataclass(frozen=True)
class NotificationReceipt:
    contract_version: str
    receipt_id: str
    repository_id: str
    alert_id: str
    idempotency_key: str
    accepted_at: str
    durable: bool

    @classmethod
    def from_dict(cls, value):
        data = _fields(value, "receipt_id repository_id alert_id idempotency_key accepted_at durable")
        if data["durable"] is not True:
            raise ContractError()
        return cls(VERSION, _text(data["receipt_id"]), _text(data["repository_id"]),
                   _text(data["alert_id"]), _text(data["idempotency_key"]),
                   _timestamp(data["accepted_at"]), True)


@dataclass(frozen=True)
class DeliveryLease:
    alert: Alert
    lease_token: str
    attempt_number: int
    lease_expires_at: str


@dataclass(frozen=True)
class DeliveryRecord:
    alert_id: str
    repository_id: str
    status: str
    attempts: int
    max_attempts: int
    available_at: str
    lease_expires_at: Optional[str]
    last_reason: str
    receipt: Optional[NotificationReceipt]
