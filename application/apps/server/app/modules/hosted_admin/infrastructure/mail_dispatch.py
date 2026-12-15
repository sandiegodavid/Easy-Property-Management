"""Single supervised sender per deployment. External calls never hold a registry writer."""

from dataclasses import dataclass
from hashlib import sha256
import json

from sqlalchemy import text

from app.modules.hosted_admin.infrastructure.invitation_delivery import MAIL, latest, audit
from app.modules.hosted_admin.infrastructure.mail_provider import unseal
from app.platform.sqlite_engine import immediate_transaction

DAY = 86400000
RECHECK = 60000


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

    def reconcile(self, engine):
        # A pre-Ready restore cannot silently forget a previously dispatched generation.
        with engine.connect() as db:
            rows = {
                r.provider_key: r
                for r in db.execute(text(MAIL + " WHERE b.reserved_at IS NOT NULL")).mappings()
            }
        intents = set()
        outcomes = set()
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
            elif record["status"] != "uncertain":
                if row.state in ("pending", "sending", "uncertain") or (
                    row.provider_id and row.provider_id != record["provider_id"]
                ):
                    raise ValueError("Provider outcome needs review")
                outcomes.add((row.provider_key, record["status"]))
        if intents != rows.keys() or any(
            (key, row.state) not in outcomes
            for key, row in rows.items()
            if row.state in ("accepted", "delivered", "bounced", "failed")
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
            AND invitation_id IN (SELECT invitation_id FROM invitation_outbox)"""),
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

    def once(self):
        if not self.reconciled:
            self.journal.reconcile(self.engine)
            self.reconciled = True
        row = self._next(self.clock())
        if not row:
            return False
        point = self.protection.checkpoint(row)
        if not point or not self.protection.ready(row):
            return False
        held = self._reserve(row, point)
        if not held:
            return False
        self.journal.append(held, "intent", point=held.checkpoint_ref, reserved=held.reserved_at)
        if not self.protection.ready(held):
            return False
        with self.engine.connect() as db:
            if (
                not current(db, held, self.clock())
                or self.clock() >= held.reserved_at + DAY - RECHECK
            ):
                return False
        try:
            status, identifier = self.provider.submit(held, unseal(self.key, held))
        except Exception:
            status, identifier = "uncertain", None
        try:
            self._finish(held, status, identifier, status)
        except Exception:
            self.reconciled = False
            raise
        return True

    def callback(self, headers, body):
        key, identifier, status, event = self.provider.callback(headers, body, self.clock())
        with self.engine.connect() as db:
            row = (
                db.execute(
                    text(MAIL + " WHERE b.provider_key=:key AND j.profile=:profile"),
                    dict(key=key, profile=self.provider.profile),
                )
                .mappings()
                .one()
            )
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
            allowed = {"sending", "uncertain"}
            if status in ("delivered", "bounced", "failed"):
                allowed.add("accepted")
            if status == "bounced":
                allowed.add("delivered")
            if live.state not in allowed or live.provider_id and live.provider_id != identifier:
                return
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
