"""Local durable routing + outbox adapter. No Notification calls inside transactions."""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from hashlib import sha256
from pathlib import Path
import sqlite3
from uuid import uuid4

from insync.contracts.delivery import (
    DeliveryLease, DeliveryPolicy, DeliveryRecord, NotificationReceipt,
)
from insync.contracts.routing import Alert, RoutingDecision, to_dict, _text
from .ports import IdempotencyConflict


def epoch(value: datetime) -> float:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("A timezone-aware datetime is required")
    return value.timestamp()


def utc(value: float) -> str:
    return datetime.fromtimestamp(value, timezone.utc).isoformat().replace("+00:00", "Z")


def encode(value) -> str:
    return json.dumps(to_dict(value), sort_keys=True, separators=(",", ":"), allow_nan=False)


SCHEMA = (
    """CREATE TABLE decisions (
        decision_id TEXT PRIMARY KEY, body TEXT NOT NULL)""",
    """CREATE TABLE submissions (
        repository_id TEXT NOT NULL, finding_key TEXT NOT NULL, assessment_key TEXT NOT NULL,
        fingerprint TEXT NOT NULL, decision_id TEXT NOT NULL REFERENCES decisions(decision_id),
        PRIMARY KEY(repository_id, finding_key, assessment_key))""",
    """CREATE TABLE outbox (
        alert_id TEXT PRIMARY KEY, repository_id TEXT NOT NULL, idempotency_key TEXT NOT NULL,
        decision_id TEXT NOT NULL REFERENCES decisions(decision_id), body TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('pending','in_flight','accepted','failed','blocked')),
        attempts INTEGER NOT NULL, max_attempts INTEGER NOT NULL,
        base_delay INTEGER NOT NULL, max_delay INTEGER NOT NULL, lease_seconds INTEGER NOT NULL,
        available_at REAL NOT NULL, lease_until REAL, lease_token TEXT,
        last_reason TEXT NOT NULL, receipt TEXT,
        UNIQUE(repository_id, idempotency_key))""",
    "CREATE INDEX outbox_due ON outbox(status, available_at)",
    """CREATE TABLE delivery_attempts (
        lease_token TEXT PRIMARY KEY, alert_id TEXT NOT NULL REFERENCES outbox(alert_id),
        attempt_number INTEGER NOT NULL, started_at REAL NOT NULL, finished_at REAL,
        outcome TEXT NOT NULL, reason TEXT NOT NULL, rule_id TEXT NOT NULL,
        rule_version TEXT NOT NULL)""",
    """CREATE TABLE operator_actions (
        action_id TEXT PRIMARY KEY, alert_id TEXT NOT NULL REFERENCES outbox(alert_id),
        acted_at REAL NOT NULL, action TEXT NOT NULL, reason TEXT NOT NULL,
        additional_attempts INTEGER NOT NULL, rule_id TEXT NOT NULL, rule_version TEXT NOT NULL)""",
)

MIGRATION_2 = (
    "ALTER TABLE operator_actions ADD COLUMN actor_id TEXT NOT NULL DEFAULT 'local-operator'",
    "ALTER TABLE operator_actions ADD COLUMN repository_id TEXT",
    "ALTER TABLE operator_actions ADD COLUMN request_key TEXT",
    "ALTER TABLE operator_actions ADD COLUMN fingerprint TEXT",
    """UPDATE operator_actions SET repository_id=(
        SELECT repository_id FROM outbox WHERE outbox.alert_id=operator_actions.alert_id)""",
    """CREATE UNIQUE INDEX operator_request_key ON operator_actions(actor_id,repository_id,request_key)
       WHERE request_key IS NOT NULL""",
    """CREATE TABLE api_receipts (
        receipt_id TEXT PRIMARY KEY, repository_id TEXT NOT NULL,
        decision_id TEXT NOT NULL REFERENCES decisions(decision_id), actor_id TEXT NOT NULL,
        received_at TEXT NOT NULL, UNIQUE(actor_id,decision_id))""",
)


class SqliteRoutingStore:
    """File-backed local store; one connection per operation, safe across workers.

    execute_once serializes routing builds under a write transaction. Keep lookup
    adapters bounded. Notification transport is always outside the transaction.
    """

    durable = True
    schema_version = 2

    def __init__(self, database, *, delivery_policy=DeliveryPolicy(), timeout_seconds=5):
        if str(database) == ":memory:":
            raise ValueError("Durable routing requires a file-backed database")
        if type(delivery_policy) is not DeliveryPolicy:
            raise ValueError("A DeliveryPolicy is required")
        self.path = Path(database).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.delivery_policy = delivery_policy
        self.timeout_seconds = timeout_seconds
        connection = self._connect()
        try:
            mode = connection.execute("PRAGMA journal_mode=WAL").fetchone()[0]
            if mode.lower() != "wal":
                raise RuntimeError("SQLite WAL mode is required")
            connection.execute("BEGIN IMMEDIATE")
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                for statement in SCHEMA:
                    connection.execute(statement)
                version = 1
            if version == 1:
                for statement in MIGRATION_2:
                    connection.execute(statement)
                connection.execute("PRAGMA user_version=2")
            elif version != self.schema_version:
                raise RuntimeError("Unsupported Orchestration database schema")
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _connect(self):
        connection = sqlite3.connect(str(self.path), timeout=self.timeout_seconds,
                                     isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA synchronous=FULL")
        return connection

    @contextmanager
    def _transaction(self, *, write=False):
        connection = self._connect()
        try:
            if write:
                connection.execute("BEGIN IMMEDIATE")
            yield connection
            if write:
                connection.commit()
        except BaseException:
            if write:
                connection.rollback()
            raise
        finally:
            connection.close()

    def execute_once(self, repository_id, finding_key, assessment_key, fingerprint, build):
        with self._transaction(write=True) as connection:
            saved = connection.execute(
                """SELECT fingerprint, body FROM submissions JOIN decisions USING(decision_id)
                   WHERE repository_id=? AND finding_key=? AND assessment_key=?""",
                (repository_id, finding_key, assessment_key)).fetchone()
            if saved:
                if saved["fingerprint"] != fingerprint:
                    raise IdempotencyConflict()
                return RoutingDecision.from_dict(json.loads(saved["body"]))
            result = RoutingDecision.from_dict(to_dict(build()))
            if result.repository_id != repository_id or result.input_digest != fingerprint:
                raise ValueError("Routing result does not match submission scope")
            connection.execute("INSERT INTO decisions VALUES (?,?)",
                               (result.decision_id, encode(result)))
            connection.execute("INSERT INTO submissions VALUES (?,?,?,?,?)",
                               (repository_id, finding_key, assessment_key, fingerprint, result.decision_id))
            policy = self.delivery_policy
            queued_at = datetime.fromisoformat(result.decided_at.replace("Z", "+00:00")).timestamp()
            for alert in result.alerts:
                connection.execute(
                    """INSERT INTO outbox
                       (alert_id,repository_id,idempotency_key,decision_id,body,status,attempts,
                        max_attempts,base_delay,max_delay,lease_seconds,available_at,last_reason)
                       VALUES (?,?,?,?,?,'pending',0,?,?,?,?,?,'delivery.queued')""",
                    (alert.alert_id, alert.repository_id, alert.idempotency_key,
                     result.decision_id, encode(alert), policy.max_attempts,
                     policy.base_delay_seconds, policy.max_delay_seconds, policy.lease_seconds, queued_at))
            return result

    def record_unkeyed(self, decision):
        result = RoutingDecision.from_dict(to_dict(decision))
        if result.alerts:
            raise ValueError("Unkeyed audit records cannot enqueue alerts")
        with self._transaction(write=True) as connection:
            connection.execute("INSERT INTO decisions VALUES (?,?)", (result.decision_id, encode(result)))

    @property
    def decisions(self):
        with self._transaction() as connection:
            rows = connection.execute("SELECT body FROM decisions ORDER BY rowid").fetchall()
        return tuple(RoutingDecision.from_dict(json.loads(row["body"])) for row in rows)

    @staticmethod
    def _expire_leases(connection, now):
        expired = connection.execute(
            "SELECT * FROM outbox WHERE status='in_flight' AND lease_until<=?", (now,)).fetchall()
        for row in expired:
            status = "failed" if row["attempts"] >= row["max_attempts"] else "pending"
            connection.execute(
                """UPDATE delivery_attempts SET finished_at=?,outcome=?,reason='delivery.lease_expired'
                   WHERE lease_token=?""", (now, status, row["lease_token"]))
            connection.execute(
                """UPDATE outbox SET status=?,available_at=?,lease_until=NULL,lease_token=NULL,
                   last_reason='delivery.lease_expired' WHERE alert_id=?""", (status, now, row["alert_id"]))

    def claim_next(self, now):
        moment = epoch(now)
        with self._transaction(write=True) as connection:
            self._expire_leases(connection, moment)
            row = connection.execute(
                """SELECT * FROM outbox WHERE status='pending' AND available_at<=?
                   ORDER BY available_at, rowid LIMIT 1""", (moment,)).fetchone()
            if row is None:
                return None
            token = str(uuid4())
            attempt = row["attempts"] + 1
            expiry = moment + row["lease_seconds"]
            connection.execute(
                """UPDATE outbox SET status='in_flight',attempts=?,lease_token=?,lease_until=?,
                   last_reason='delivery.lease_acquired' WHERE alert_id=?""",
                (attempt, token, expiry, row["alert_id"]))
            connection.execute(
                """INSERT INTO delivery_attempts VALUES (?,?,?,?,NULL,'in_flight',
                   'delivery.lease_acquired','delivery.handoff','0.1')""",
                (token, row["alert_id"], attempt, moment))
            alert = Alert.from_dict(json.loads(row["body"]))
            return DeliveryLease(alert, token, attempt, utc(expiry))

    @staticmethod
    def _current(connection, lease, now):
        return connection.execute(
            """SELECT * FROM outbox WHERE alert_id=? AND lease_token=?
               AND status='in_flight' AND lease_until>?""",
            (lease.alert.alert_id, lease.lease_token, now)).fetchone()

    def accept(self, lease, receipt, now):
        validated = NotificationReceipt.from_dict(to_dict(receipt))
        if (validated.repository_id != lease.alert.repository_id
                or validated.alert_id != lease.alert.alert_id
                or validated.idempotency_key != lease.alert.idempotency_key):
            raise ValueError("Receipt does not match leased alert")
        moment = epoch(now)
        with self._transaction(write=True) as connection:
            row = self._current(connection, lease, moment)
            if row is None:
                return False
            if (validated.repository_id != row["repository_id"]
                    or validated.alert_id != row["alert_id"]
                    or validated.idempotency_key != row["idempotency_key"]):
                raise ValueError("Receipt does not match persisted alert scope")
            connection.execute(
                """UPDATE outbox SET status='accepted',receipt=?,lease_token=NULL,lease_until=NULL,
                   last_reason='delivery.accepted' WHERE alert_id=?""",
                (encode(validated), row["alert_id"]))
            connection.execute(
                """UPDATE delivery_attempts SET finished_at=?,outcome='accepted',reason='delivery.accepted'
                   WHERE lease_token=?""", (moment, lease.lease_token))
            return True

    def fail(self, lease, reason, now, *, blocked=False):
        reason = _text(reason)
        moment = epoch(now)
        with self._transaction(write=True) as connection:
            row = self._current(connection, lease, moment)
            if row is None:
                return False
            status = "blocked" if blocked else (
                "failed" if row["attempts"] >= row["max_attempts"] else "pending")
            delay = min(row["max_delay"], row["base_delay"] *
                        2 ** min(row["attempts"] - 1, row["max_delay"].bit_length()))
            connection.execute(
                """UPDATE outbox SET status=?,available_at=?,lease_token=NULL,lease_until=NULL,
                   last_reason=? WHERE alert_id=?""", (status, moment + delay, reason, row["alert_id"]))
            connection.execute(
                "UPDATE delivery_attempts SET finished_at=?,outcome=?,reason=? WHERE lease_token=?",
                (moment, status, reason, lease.lease_token))
            return True

    def retry_failed(self, alert_id, *, reason, additional_attempts=1, now,
                     actor_id="local-operator", request_key=None):
        reason = _text(reason, identifier=False)
        actor_id = _text(actor_id)
        request_key = _text(request_key) if request_key is not None else None
        if type(additional_attempts) is not int or not 1 <= additional_attempts <= 1000:
            raise ValueError("Additional attempts must be an integer from 1 to 1000")
        moment = epoch(now)
        with self._transaction(write=True) as connection:
            row = connection.execute("SELECT * FROM outbox WHERE alert_id=?", (alert_id,)).fetchone()
            if row is None:
                raise ValueError("Unknown delivery")
            fingerprint = sha256(json.dumps(
                (alert_id, reason, additional_attempts), separators=(",", ":")).encode()).hexdigest()
            if request_key is not None:
                original = connection.execute(
                    """SELECT * FROM operator_actions
                       WHERE actor_id=? AND repository_id=? AND request_key=?""",
                    (actor_id, row["repository_id"], request_key)).fetchone()
                if original:
                    if original["fingerprint"] != fingerprint:
                        raise IdempotencyConflict()
                    return dict(original)
            if row["status"] not in ("failed", "blocked"):
                raise ValueError("Only failed or blocked deliveries can be retried")
            budget = row["max_attempts"] + additional_attempts
            connection.execute(
                """UPDATE outbox SET status='pending',max_attempts=?,available_at=?,
                   last_reason='operator.retry' WHERE alert_id=?""", (budget, moment, alert_id))
            action_id = str(uuid4())
            connection.execute(
                """INSERT INTO operator_actions
                   (action_id,alert_id,acted_at,action,reason,additional_attempts,rule_id,rule_version,
                    actor_id,repository_id,request_key,fingerprint)
                   VALUES (?,?,?,'retry',?,?,'delivery.operator_retry','0.1',?,?,?,?)""",
                (action_id, alert_id, moment, reason, additional_attempts,
                 actor_id, row["repository_id"], request_key, fingerprint))
            return dict(connection.execute(
                "SELECT * FROM operator_actions WHERE action_id=?", (action_id,)).fetchone())

    def record_api_receipt(self, repository_id, actor_id, decision_id, now):
        repository_id, actor_id = _text(repository_id), _text(actor_id)
        with self._transaction(write=True) as connection:
            decision = connection.execute("SELECT body FROM decisions WHERE decision_id=?",
                                          (decision_id,)).fetchone()
            if decision is None or json.loads(decision["body"])["repository_id"] != repository_id:
                raise ValueError("Decision is outside receipt scope")
            row = connection.execute("SELECT * FROM api_receipts WHERE actor_id=? AND decision_id=?",
                                     (actor_id, decision_id)).fetchone()
            if row is None:
                connection.execute("INSERT INTO api_receipts VALUES (?,?,?,?,?)",
                                   (str(uuid4()), repository_id, decision_id, actor_id, utc(epoch(now))))
                row = connection.execute("SELECT * FROM api_receipts WHERE actor_id=? AND decision_id=?",
                                         (actor_id, decision_id)).fetchone()
            return dict(row) | {"durable": True}

    def get_decision(self, repository_id, decision_id):
        with self._transaction() as connection:
            row = connection.execute("SELECT body FROM decisions WHERE decision_id=?", (decision_id,)).fetchone()
        result = RoutingDecision.from_dict(json.loads(row["body"])) if row else None
        return result if result and result.repository_id == repository_id else None

    @staticmethod
    def _record(row):
        return DeliveryRecord(
            row["alert_id"], row["repository_id"], row["status"], row["attempts"], row["max_attempts"],
            utc(row["available_at"]), utc(row["lease_until"]) if row["lease_until"] is not None else None,
            row["last_reason"], NotificationReceipt.from_dict(json.loads(row["receipt"]))
            if row["receipt"] else None)

    def get_delivery(self, alert_id):
        with self._transaction() as connection:
            row = connection.execute("SELECT * FROM outbox WHERE alert_id=?", (alert_id,)).fetchone()
        return self._record(row) if row else None

    def list_deliveries(self, *, repository_id=None, status=None, limit=None, offset=0):
        clauses, parameters = [], []
        if repository_id is not None:
            clauses.append("repository_id=?")
            parameters.append(repository_id)
        if status is not None:
            clauses.append("status=?")
            parameters.append(status)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self._transaction() as connection:
            rows = connection.execute("SELECT * FROM outbox" + where + " ORDER BY rowid LIMIT ? OFFSET ?",
                                      (*parameters, -1 if limit is None else limit, offset)).fetchall()
        return tuple(self._record(row) for row in rows)

    def list_attempts(self, alert_id, *, limit=None, offset=0):
        with self._transaction() as connection:
            rows = connection.execute(
                "SELECT * FROM delivery_attempts WHERE alert_id=? ORDER BY attempt_number LIMIT ? OFFSET ?",
                (alert_id, -1 if limit is None else limit, offset)).fetchall()
        return tuple(dict(row) for row in rows)

    def list_operator_actions(self, alert_id, *, limit=None, offset=0):
        with self._transaction() as connection:
            rows = connection.execute(
                "SELECT * FROM operator_actions WHERE alert_id=? ORDER BY rowid LIMIT ? OFFSET ?",
                (alert_id, -1 if limit is None else limit, offset)).fetchall()
        return tuple(dict(row) for row in rows)
