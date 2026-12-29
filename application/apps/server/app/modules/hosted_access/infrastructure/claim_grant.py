"""Short-lived signed authority for one pre-registered source and one exact request."""

from base64 import urlsafe_b64encode, urlsafe_b64decode
import json
from cryptography.exceptions import InvalidSignature
from sqlalchemy import text
from app.modules.hosted_access.application.managed_provider import ProviderDenied
from app.modules.hosted_access.infrastructure.source_lifecycle import (
    UNMETERED_STORAGE_MODE,
    LifecycleProof,
    SourceLifecycle,
)

DOMAIN = b"epm/automatic-claim/v1:"
TTL = 15000


def sign(signer, row, command, now):
    until = now + TTL
    if command.intent.kind == "claim":
        until = min(until, row.expires)
    message = json.dumps(
        dict(
            key=signer.key_id,
            subject=row.claim_subject,
            email=row.email,
            epoch=row.epoch,
            revision=row.rev,
            policy=row.desired_policy_id,
            origin=row.origin,
            issuer=row.issuer,
            command=command.operation_id,
            request=command.request_hash,
            expires=until,
        ),
        sort_keys=True,
    ).encode()
    return urlsafe_b64encode(signer.key.sign(DOMAIN + message) + message).decode()


def verify(value, command, inputs, binding):
    try:
        raw = urlsafe_b64decode(value)
        data = json.loads(raw[64:])
        key = inputs.central_key(binding, "central_identity", data["key"])
        if key is None:
            raise ProviderDenied()
        key.verify(raw[:64], DOMAIN + raw[64:])
    except InvalidSignature, ValueError, KeyError, TypeError:
        raise ProviderDenied() from None
    if (
        command.intent.kind not in ("claim", "enable")
        or data["command"] != command.operation_id
        or data["request"] != command.request_hash
        or data["origin"] != binding.target_origin
        or data["epoch"] != binding.access_epoch
        or data["issuer"] != binding.issuer
        or not inputs.clock() < data["expires"] <= inputs.clock() + TTL
    ):
        raise ProviderDenied()
    return data


class GrantOwner:
    def __init__(self, data, engine):
        self.data = data
        self.engine = engine

    def verify(self, command, binding):
        with self.engine.connect() as db:
            if not db.scalar(
                text("""SELECT 1 FROM access_meta WHERE id=1 AND effective_policy_id=:policy
                AND storage_mode=:storage_mode AND usable_bytes IS NULL
                AND email_key=:email AND access_epoch=:epoch AND maintenance_operation_id IS NULL"""),
                self.data | dict(storage_mode=UNMETERED_STORAGE_MODE),
            ):
                raise ProviderDenied()
        return LifecycleProof(
            binding,
            command.request_hash,
            self.data["expires"],
            self.data["email"],
            binding.assignment_revision,
        )


class _BindingChanged(Exception):
    pass


def execute_grant(lifecycle, inputs, actor, call):
    current = lifecycle.binding()
    command = call.command
    data = verify(call.claim_proof, command, inputs, current)
    previous = lifecycle.original(actor, command.reference())
    if previous is not None:
        return previous
    rev = data["revision"] + (1 if command.intent.kind == "claim" else 2)
    if current.assignment_revision >= rev:
        raise ProviderDenied()
    projected = current.model_copy(update=dict(subject=data["subject"], assignment_revision=rev))

    def binding():
        if lifecycle.binding() != current:
            raise _BindingChanged()
        return projected

    scoped = SourceLifecycle(
        inputs.engine,
        mutation=lifecycle.mutation,
        binding=binding,
        clock=inputs.clock,
        proof_owner=GrantOwner(data, inputs.engine),
    )
    try:
        return scoped.execute(actor, command)
    except _BindingChanged:
        previous = lifecycle.original(actor, command.reference())
        if previous is not None:
            return previous
        raise ProviderDenied() from None
