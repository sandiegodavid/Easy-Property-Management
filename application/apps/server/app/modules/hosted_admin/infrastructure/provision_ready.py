"""Commit Ready, one capacity conversion and a sealed first generation together."""

from base64 import urlsafe_b64encode
from hashlib import sha256
from secrets import token_urlsafe, token_bytes
from uuid import UUID, uuid5
import json

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import text

from app.modules.hosted_admin.application.pilot_contracts import AdminResult
from app.modules.hosted_admin.infrastructure.admin_control import INVITATION_TTL_MS
from app.modules.hosted_admin.infrastructure.policy_bootstrap import PILOT_V1_USABLE_BYTES


def sealed_generation(key, params):
    ephemeral = X25519PrivateKey.generate()
    secret = HKDF(algorithm=SHA256(), length=32, salt=None, info=b"epm/invitation/v1").derive(
        ephemeral.exchange(key)
    )
    token = token_urlsafe(32)
    nonce = token_bytes(12)
    aad = invitation_aad(params)
    encrypted = AESGCM(secret).encrypt(nonce, token.encode(), aad)
    return dict(
        token_hash=sha256(token.encode()).hexdigest(),
        payload=urlsafe_b64encode(
            ephemeral.public_key().public_bytes_raw() + nonce + encrypted
        ).decode(),
    )


def queue_invitation(db, p, key, generation=1, reissue_key=None):
    watermark = db.scalar(
        text(
            "UPDATE control_meta SET registry_generation=registry_generation+1 RETURNING registry_generation"
        )
    )
    invitation = str(uuid5(UUID(p["op"]), f"invite:{generation}"))
    p.update(
        invitation=invitation,
        generation=generation,
        reissue_key=reissue_key,
        watermark=watermark,
        expires=p["now"] + INVITATION_TTL_MS,
        provider=sha256(f"{p['deployment']}:{invitation}".encode()).hexdigest(),
    )
    p.update(sealed_generation(key, p))
    db.execute(
        text("""INSERT INTO invitations(invitation_id,operator_id,token_hash,email_key,
        assignment_revision,access_epoch,state,expires_at,created_at,revision)
        VALUES(:invitation,:operator,:token_hash,:email,:rev,:epoch,'pending_delivery',:expires,:now,1)"""),
        p,
    )
    db.execute(
        text("""INSERT INTO invitation_outbox(invitation_id,operation_id,generation,state,
        revision,registry_watermark,provider_key,sealed_payload,reissue_key)
        VALUES(:invitation,:op,:generation,'pending',1,:watermark,:provider,:payload,:reissue_key)"""),
        p,
    )


def finalize(db, row, receipt, key, now):
    from app.modules.hosted_admin.infrastructure.initial_subscription import confirm_initial
    from app.modules.hosted_access.application.source_contracts import initial_policy

    # Worker._validated requires the initialize receipt for this exact assignment digest.
    confirm_initial(db, row.operation_id, initial_policy(row), now)
    proof = receipt.protection
    p = dict(
        op=row.operation_id,
        operator=row.operator_id,
        ws=row.workspace_id,
        epoch=row.access_epoch,
        rev=row.assignment_revision + 1,
        now=now,
        ref=receipt.evidence_ref,
        email=row.email_key,
        origin=f"https://{row.workspace_slug}.{receipt.effect.deployment.domain}",
        deployment=row.deployment_id,
        usage=proof.usage,
        limit=PILOT_V1_USABLE_BYTES,
        point=proof.operator_point,
        captured=proof.captured,
        verified=proof.verified,
        result=AdminResult(
            resource_id=row.operator_id, revision=row.assignment_revision + 1, state="ready"
        ).model_dump_json(),
    )
    db.execute(
        text("""UPDATE component_deployments SET state='applied',observed_release_id=desired_release_id,
        observation_ref=:ref,observed_at=:verified,revision=revision+1
        WHERE component_deployment_id=:component"""),
        p | dict(component=row.component_deployment_id),
    )
    db.execute(
        text("""UPDATE capacity_commitments SET state='active', updated_at=:now,
        revision=revision+1 WHERE operator_id=:operator AND state='pending'"""),
        p,
    )
    db.execute(
        text("""UPDATE operators SET setup_state='ready_for_claim',updated_at=:now,
        revision=:rev WHERE operator_id=:operator"""),
        p,
    )

    db.execute(
        text("""INSERT INTO operator_source_observations(operator_id,workspace_id,access_epoch,
        effective_enabled,usage_bytes,usable_bytes,source_revision,observed_at,checked_at,freshness_state,revision)
        VALUES(:operator,:ws,:epoch,0,:usage,:limit,1,:verified,:now,'known',1)
        ON CONFLICT(operator_id) DO UPDATE SET
        workspace_id=excluded.workspace_id,access_epoch=excluded.access_epoch,
        effective_enabled=excluded.effective_enabled,usage_bytes=excluded.usage_bytes,
        usable_bytes=excluded.usable_bytes,source_revision=excluded.source_revision,
        observed_at=excluded.observed_at,checked_at=excluded.checked_at,
        freshness_state=excluded.freshness_state,
        revision=operator_source_observations.revision+1"""),
        p,
    )
    db.execute(
        text("""INSERT INTO workspace_recovery_status(operator_id,workspace_id,source_epoch,
        source_revision,latest_point_ref,captured_at,verified_at,checked_at,observed_at,protection_state,revision)
        VALUES(:operator,:ws,:epoch,1,:point,:captured,:verified,:verified,:now,'healthy',1)
        ON CONFLICT(operator_id) DO UPDATE SET
        workspace_id=excluded.workspace_id,source_epoch=excluded.source_epoch,
        source_revision=excluded.source_revision,latest_point_ref=excluded.latest_point_ref,
        captured_at=excluded.captured_at,verified_at=excluded.verified_at,
        checked_at=excluded.checked_at,observed_at=excluded.observed_at,
        dirty_since=NULL,protection_state=excluded.protection_state,
        revision=workspace_recovery_status.revision+1"""),
        p,
    )
    queue_invitation(db, p, key)
    return p["result"]


def invitation_aad(params):
    return json.dumps(
        [
            params[k]
            for k in (
                "deployment",
                "operator",
                "origin",
                "email",
                "epoch",
                "generation",
                "invitation",
                "expires",
            )
        ],
        separators=(",", ":"),
    ).encode()
