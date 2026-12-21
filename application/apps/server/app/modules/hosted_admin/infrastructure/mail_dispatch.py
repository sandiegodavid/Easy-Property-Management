"""Single supervised sender per deployment. External calls never hold a registry writer."""

from dataclasses import dataclass
from hashlib import sha256
import json
import logging

from sqlalchemy import text

from app.modules.hosted_admin.infrastructure.invitation_delivery import MAIL, latest, audit
from app.modules.hosted_admin.infrastructure.mail_provider import PermanentDeliveryError, unseal
from app.platform.sqlite_engine import immediate_transaction

DAY = 86400000
RECHECK = 60000
LOG = logging.getLogger(__name__)
_OUTCOME_RANK = {"accepted": 1, "delivered": 2, "failed": 3, "bounced": 4}


def _allowed_previous_states(status):
    allowed = {"sending", "uncertain"}
    if status in ("delivered", "bounced", "failed"):
        allowed.add("accepted")
    if status == "bounced":
        allowed.add("delivered")
    return allowed


def _apply_outcome(db, row, status, identifier, now):
    db.execute(
        text("""UPDATE invitation_outbox SET state=:state, provider_id=:provider,
      sealed_payload=CASE WHEN :state='uncertain' THEN sealed_payload END,revision=revision+1
      WHERE invitation_id=:id"""),
        dict(state=status, provider=identifier, id=row.invitation),
    )
    if status in ("accepted", "delivered"):
        db.execute(
            text(
                """UPDATE invitations SET state='sent',revision=revision+1 WHERE invitation_id=:id AND state='pending_delivery'"""
            ),
            dict(id=row.invitation),
        )
    audit(db, row, "mail_" + status, now)


def evidence(row):
    return {
        name: row[name]
        for name in (
            "deployment",
            "operator",
            "operation_id",
            "rev",
            "epoch",
            "generation",
            "provider_key",
            "registry_watermark",
            "invitation",
        )
    }


class Journal:
    def __init__(self, store, deployment):
        self.store = store
        self.deployment = deployment
        self.prefix = f"deployments/{deployment}/mail/"

    def append(self, row, event, **extra):
        if row.deployment != self.deployment:
            raise ValueError("Unexpected deployment")
        body = json.dumps(evidence(row) | dict(event=event, **extra), sort_keys=True).encode()
        key = self.prefix + row.provider_key + "/" + event
        if not self.store.head_object(key).exists:
            self.store.put_object(key, body, sha256_hex=sha256(body).hexdigest())
        if self.store.get_object(key, max_bytes=4096)[0] != body:
            raise ValueError("Unverified dispatch record")

    def records(self):
        token = None
        while True:
            keys, token = self.store.list_objects_page(self.prefix, continuation_token=token)
            for key in keys:
                yield json.loads(self.store.get_object(key, max_bytes=4096)[0])
            if not token:
                break

    def _scan_records(self, rows):
        intents = set()
        outcomes: dict[str, list[dict]] = {}
        for record in self.records():
            row = rows.get(record["provider_key"])
            if (
                not row
                or not evidence(row).items() <= record.items()
                or record["point"] != row.checkpoint_ref
            ):
                raise ValueError("Dispatch history needs review")
            if record["event"] == "intent":
                if record["reserved"] != row.reserved_at:
                    raise ValueError("Budget history needs review")
                intents.add(row.provider_key)
            elif record["status"] == "uncertain":
                outcomes.setdefault(row.provider_key, [])
            else:
                if row.provider_id and row.provider_id != record["provider_id"]:
                    raise ValueError("Provider outcome needs review")
                outcomes.setdefault(row.provider_key, []).append(record)
        return intents, outcomes

    def _adopt_outcomes(self, engine, rows, outcomes, clock):
        adopted: dict[str, str] = {}
        for key, records in outcomes.items():
            row = rows[key]
            if row.state == "suppressed":
                continue
            cur_state, cur_provider = row.state, row.provider_id
            pending = []
            for rec in sorted(records, key=lambda r: _OUTCOME_RANK.get(r["status"], 99)):
                status, provider_id = rec["status"], rec["provider_id"]
                if cur_provider and cur_provider != provider_id:
                    raise ValueError("Provider outcome needs review")
                if cur_state == status:
                    continue
                if cur_state in _allowed_previous_states(status):
                    pending.append((status, provider_id))
                    cur_state, cur_provider = status, provider_id
                elif _OUTCOME_RANK.get(cur_state, 0) < _OUTCOME_RANK.get(status, 0):
                    raise ValueError("Provider outcome needs review")
            if pending:
                now = clock() if clock else row.reserved_at
                with immediate_transaction(engine) as db:
                    for status, provider_id in pending:
                        _apply_outcome(db, row, status, provider_id, now)
                adopted[key] = cur_state
        return adopted

    def reconcile(self, engine, *, clock=None):
        # A pre-Ready restore cannot silently forget a previously dispatched generation.
        with engine.connect() as db:
            rows = {
                r.provider_key: r
                for r in db.execute(
                    text(
                        """SELECT reserved.*, EXISTS(
                    SELECT 1 FROM admin_audit audit WHERE audit.operation_id=reserved.operation_id
                    AND audit.action GLOB 'mail_*'
                    AND json_extract(audit.safe_facts_json,'$.generation')=reserved.generation
                    ) AS attempted FROM ("""
                        + MAIL
                        + " WHERE b.reserved_at IS NOT NULL) reserved"
                    )
                ).mappings()
            }
        intents, outcomes = self._scan_records(rows)
        for key, row in rows.items():
            if key in intents:
                continue
            if (
                (
                    row.state == "sending"
                    or (
                        row.state == "suppressed"
                        and row.lifecycle in ("expired", "revoked")
                        and row.claim_id is None
                        and row.retry_at == row.reserved_at + RECHECK
                    )
                )
                and not row.attempted
                and row.provider_id is None
                and row.checkpoint_ref
                and key not in outcomes
            ):
                self.append(row, "intent", point=row.checkpoint_ref, reserved=row.reserved_at)
                intents.add(key)
            else:
                raise ValueError("Incomplete dispatch history")
        adopted = self._adopt_outcomes(engine, rows, outcomes, clock)
        recorded_states = {(key, rec["status"]) for key, recs in outcomes.items() for rec in recs}
        if any(
            (key, adopted.get(key, row.state)) not in recorded_states
            for key, row in rows.items()
            if adopted.get(key, row.state) in ("accepted", "delivered", "bounced", "failed")
        ):
            raise ValueError("Incomplete dispatch history")


def current(db, row, now):
    found = latest(db, row.operation_id)
    if (
        not found
        or not found.eligible
        or found.invitation != row.invitation
        or found.expires <= now
        or found.lifecycle != "pending_delivery"
        or found.revision != row.revision
        or found.sealed_payload != row.sealed_payload
    ):
        return None
    return found


@dataclass(frozen=True)
class Policy:
    key: object
    clock: object
    budget: int


class Sender:
    def __init__(self, engine, provider, protection, journal, policy):
        self.engine = engine
        self.provider = provider
        self.protection = protection
        self.journal = journal
        self.key = policy.key
        self.clock = policy.clock
        self.budget = policy.budget
        self.reconciled = False

    def _next(self, now):
        with immediate_transaction(self.engine) as db:
            db.execute(
                text("""UPDATE invitations SET state='expired',revision=revision+1
            WHERE expires_at<=:now AND state IN ('pending_delivery','sent')
            AND invitation_id IN (
                SELECT invitation_id FROM invitation_outbox WHERE claim_phase IS NULL
            )"""),
                dict(now=now),
            )
            db.execute(
                text("""UPDATE invitation_outbox SET state='uncertain',revision=revision+1
            WHERE state='sending' AND reserved_at<=:cutoff"""),
                dict(cutoff=now - DAY + RECHECK),
            )
            return (
                db.execute(
                    text(
                        MAIL
                        + """ WHERE j.deployment_id=:deployment AND j.profile=:profile AND eligible=1 AND i.state='pending_delivery'
                AND b.state IN ('pending','uncertain','sending') AND coalesce(b.retry_at,0)<=:now
                AND (b.reserved_at IS NULL OR b.reserved_at>:cutoff)
                ORDER BY b.reserved_at IS NULL, coalesce(b.retry_at,0), b.registry_watermark LIMIT 1"""
                    ),
                    dict(
                        deployment=self.journal.deployment,
                        profile=self.provider.profile,
                        now=now,
                        cutoff=now - DAY + RECHECK,
                    ),
                )
                .mappings()
                .first()
            )

    def _reserve(self, row, point):
        with immediate_transaction(self.engine) as db:
            now = self.clock()
            if not current(db, row, now):
                return None
            if (
                row.reserved_at is None
                and db.scalar(
                    text("SELECT count(*) FROM invitation_outbox WHERE reserved_at>=:start"),
                    dict(start=now - DAY),
                )
                >= self.budget
            ):
                db.execute(
                    text("""UPDATE invitation_outbox SET retry_at=:due,revision=revision+1
                    WHERE invitation_id=:id"""),
                    dict(due=now + RECHECK, id=row.invitation),
                )
                return None
            db.execute(
                text("""UPDATE invitation_outbox SET state='sending',reserved_at=coalesce(reserved_at,:now),
            checkpoint_ref=coalesce(checkpoint_ref,:point),retry_at=:due,revision=revision+1 WHERE invitation_id=:invitation"""),
                dict(point=point, now=now, due=now + RECHECK, invitation=row.invitation),
            )
            return latest(db, row.operation_id)

    def _submit(self, held):
        try:
            token = unseal(self.key, held)
        except Exception as exc:
            LOG.error(
                "Invitation unseal failed %s gen=%s (%s)",
                held.operation_id,
                held.generation,
                type(exc).__name__,
            )
            raise
        try:
            return self.provider.submit(held, token)
        except PermanentDeliveryError as exc:
            LOG.warning(
                "Invitation delivery rejected %s gen=%s (%s)",
                held.operation_id,
                held.generation,
                type(exc).__name__,
            )
            return "failed", None
        except Exception as exc:
            LOG.warning(
                "Invitation delivery uncertain %s gen=%s (%s)",
                held.operation_id,
                held.generation,
                type(exc).__name__,
            )
            return "uncertain", None

    def _projection_ready(self, row):
        try:
            return self.protection.ready(row)
        except TimeoutError, ConnectionError:
            return False

    def _ready(self):
        now = self.clock()
        while row := self._next(now):
            point = self.protection.checkpoint(row)
            if point and self._projection_ready(row):
                return self._reserve(row, point)
            with immediate_transaction(self.engine) as db:
                db.execute(
                    text("""UPDATE invitation_outbox SET retry_at=:due,revision=revision+1
                    WHERE invitation_id=:id AND revision=:revision"""),
                    dict(due=now + RECHECK, id=row.invitation, revision=row.revision),
                )
        return None

    def once(self):
        if not self.reconciled:
            self.journal.reconcile(self.engine, clock=self.clock)
            self.reconciled = True
        while held := self._ready():
            self.journal.append(
                held, "intent", point=held.checkpoint_ref, reserved=held.reserved_at
            )
            if self._projection_ready(held):
                break
        else:
            return False
        with self.engine.connect() as db:
            if (
                not current(db, held, self.clock())
                or self.clock() >= held.reserved_at + DAY - RECHECK
            ):
                return False
        status, identifier = self._submit(held)
        try:
            self._finish(held, status, identifier, status)
        except Exception:
            self.reconciled = False
            raise
        return True

    def callback(self, headers, body):
        parsed = self.provider.callback(headers, body, self.clock())
        if parsed is None:
            return
        key, identifier, status, event = parsed
        with self.engine.connect() as db:
            row = (
                db.execute(
                    text(
                        MAIL
                        + " WHERE b.provider_key=:key AND j.profile=:profile AND j.deployment_id=:deployment"
                    ),
                    dict(
                        key=key,
                        profile=self.provider.profile,
                        deployment=self.journal.deployment,
                    ),
                )
                .mappings()
                .first()
            )
        if row is None:
            raise ValueError("Unknown provider receipt")
        try:
            self._finish(row, status, identifier, event)
        except Exception:
            self.reconciled = False
            raise

    def _finish(self, row, status, identifier, event):
        if not row.reserved_at or row.provider_id and row.provider_id != identifier:
            raise ValueError("Unknown provider receipt")
        self.journal.append(
            row, event, point=row.checkpoint_ref, status=status, provider_id=identifier
        )
        with immediate_transaction(self.engine) as db:
            now = self.clock()
            live = latest(db, row.operation_id)
            if (
                not live
                or live.invitation != row.invitation
                or live.lifecycle not in ("sent", "pending_delivery")
                or live.expires <= now
            ):
                return
            if (
                live.state not in _allowed_previous_states(status)
                or live.provider_id
                and live.provider_id != identifier
            ):
                return
            _apply_outcome(db, row, status, identifier, now)
