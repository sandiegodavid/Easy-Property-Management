"""Development-only one-use browser flows. Restart discards all incomplete proofs."""

from hashlib import sha256
from hmac import digest, compare_digest
from secrets import token_bytes, token_urlsafe
import json

from sqlalchemy import text
from app.modules.hosted_access.infrastructure.automatic_claim import (
    Claims,
    VerifiedClaim,
    authorized,
)
from app.modules.hosted_admin.infrastructure.invitation_delivery import latest
from common import LOCAL_HOST_SUFFIX, LOCAL_LOGIN_HOST, is_valid_local_host
from local_claim import LocalSource, probe, test_subject

LOGIN = LOCAL_LOGIN_HOST
MAX_FLOWS = 256


class Login:
    def __init__(self, worker, redeem):
        self.worker, self.redeem = worker, redeem
        self.claims = Claims(worker.engine, worker.clock, LocalSource())
        self.key = token_bytes(32)
        self.tickets = {}

    def issue(self, stage, row, browser, *, hashed=False):
        now = self.worker.clock()
        self.tickets = {k: v for k, v in self.tickets.items() if v["expires"] > now}
        if len(self.tickets) >= MAX_FLOWS:
            raise ValueError
        state = token_urlsafe(32)
        data = dict(
            stage=stage,
            op=row.operation_id,
            id=row.invitation,
            epoch=row.epoch,
            canonical=row.origin,
            browser=f"http://{row.slug}.{LOCAL_HOST_SUFFIX}",
            version=1,
            audience=LOGIN if stage == "callback" else f"{row.slug}.{LOCAL_HOST_SUFFIX}",
            issuer=LOGIN,
            nonce=browser if hashed else sha256(browser.encode()).hexdigest(),
            expires=now + 60000,
        )
        self.tickets[state] = data
        return state + "." + self._signature(state, data)

    def _signature(self, state, data):
        return digest(self.key, (state + json.dumps(data, sort_keys=True)).encode(), "sha256").hex()

    def consume(self, stage, host, ticket):
        state, signature = ticket.split(".")
        data = self.tickets[state]
        if (
            not compare_digest(signature, self._signature(state, data))
            or data["stage"] != stage
            or data["audience"] != host
            or data["expires"] <= self.worker.clock()
        ):
            raise ValueError
        del self.tickets[state]
        with self.worker.engine.connect() as db:
            row = latest(db, data["op"])
        if (
            row.profile != "local_docker"
            or row.invitation != data["id"]
            or row.epoch != data["epoch"]
            or row.origin != data["canonical"]
            or f"http://{row.slug}.{LOCAL_HOST_SUFFIX}" != data["browser"]
        ):
            raise ValueError
        return row, data

    def lookup(self, host):
        if not is_valid_local_host(host):
            raise ValueError
        with self.worker.engine.connect() as db:
            op = db.scalar(
                text("""SELECT j.operation_id FROM provisioning_jobs j
            JOIN operators p USING(operator_id)
            WHERE p.workspace_slug=:slug AND j.profile='local_docker' AND j.state='succeeded'"""),
                dict(slug=host.split(".")[0]),
            )
            return latest(db, op)

    def active(self, row):
        with self.worker.engine.connect() as db:
            live = latest(db, row.operation_id)
            if (
                live.invitation != row.invitation
                or live.claim_phase != "active"
                or not authorized(db, live, self.worker.clock())
            ):
                raise ValueError
        return live

    def begin(self, host, body):
        row = self.lookup(host)
        if body.get("code"):
            self.redeem(self.worker, host, body["code"])
        elif not row.claim_id:
            raise ValueError
        nonce = token_urlsafe(32)
        return dict(ticket=self.issue("callback", row, nonce), nonce=nonce)

    def callback(self, host, body):
        row, data = self.consume("callback", host, body["ticket"])
        if body["account"] != "invited":
            return dict(
                error="mismatch", retry=self.issue("callback", row, data["nonce"], hashed=True)
            )
        return dict(
            ticket=self.issue("complete", row, data["nonce"], hashed=True), origin=data["browser"]
        )

    def complete(self, host, body):
        row, data = self.consume("complete", host, body["ticket"])
        nonce = sha256(body["nonce"].encode()).hexdigest()
        if not compare_digest(data["nonce"], nonce):
            raise ValueError
        self.worker.journal.reconcile(self.worker.engine)
        proof = VerifiedClaim(
            row.invitation,
            row.token_hash,
            row.operator,
            row.issuer,
            test_subject(row.email),
            row.email,
            row.profile,
        )
        result = self.claims.start(proof)
        if result.get("state") == "claim_needs_checking":
            return dict(result, retry=self.issue("complete", row, nonce, hashed=True))
        if "state" in result:
            return result
        return dict(session=probe(self.active(row), "session"))

    def dispatch(self, host, body):
        if body["action"] == "active":
            self.active(self.lookup(host))
            return dict(active=True)
        return {"begin": self.begin, "callback": self.callback, "complete": self.complete}[
            body["action"]
        ](host, body)
