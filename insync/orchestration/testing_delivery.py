"""TEST-ONLY durable Notification inbox. Sends no notifications to anyone.

This proves consumer dedupe/ACK loss with a real local commit. It is not a
production Notification adapter and supplies no channel or human outcome.
"""

from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from insync.contracts.delivery import NotificationReceipt
from insync.contracts.routing import Alert, VERSION, to_dict


class SqliteTestNotificationInbox:
    test_only = True
    durable = True

    def __init__(self, database, *, clock=lambda: datetime.now(timezone.utc)):
        if str(database) == ":memory:":
            raise ValueError("A file-backed test inbox is required")
        self.path = Path(database).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        connection = self._connect()
        try:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("""CREATE TABLE IF NOT EXISTS test_notification_inbox (
                repository_id TEXT NOT NULL, idempotency_key TEXT NOT NULL,
                fingerprint TEXT NOT NULL, receipt TEXT NOT NULL,
                PRIMARY KEY(repository_id,idempotency_key))""")
            connection.commit()
        finally:
            connection.close()

    def _connect(self):
        connection = sqlite3.connect(str(self.path), timeout=5, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA synchronous=FULL")
        return connection

    def accept(self, alert):
        validated = Alert.from_dict(to_dict(alert))
        body = json.dumps(to_dict(validated), sort_keys=True, separators=(",", ":"), allow_nan=False)
        fingerprint = sha256(body.encode()).hexdigest()
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM test_notification_inbox WHERE repository_id=? AND idempotency_key=?",
                (validated.repository_id, validated.idempotency_key)).fetchone()
            if row:
                if row["fingerprint"] != fingerprint:
                    raise ValueError("Test inbox key reused with different alert content")
                receipt = NotificationReceipt.from_dict(json.loads(row["receipt"]))
            else:
                now = self.clock()
                if now.tzinfo is None or now.utcoffset() is None:
                    raise ValueError("A timezone-aware clock is required")
                receipt = NotificationReceipt(
                    VERSION, str(uuid4()), validated.repository_id, validated.alert_id,
                    validated.idempotency_key,
                    now.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"), True)
                connection.execute("INSERT INTO test_notification_inbox VALUES (?,?,?,?)",
                                   (validated.repository_id, validated.idempotency_key,
                                    fingerprint, json.dumps(to_dict(receipt))))
            connection.commit()
            return receipt
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    @property
    def receipts(self):
        connection = self._connect()
        try:
            rows = connection.execute("SELECT receipt FROM test_notification_inbox ORDER BY rowid").fetchall()
            return tuple(NotificationReceipt.from_dict(json.loads(row["receipt"])) for row in rows)
        finally:
            connection.close()
