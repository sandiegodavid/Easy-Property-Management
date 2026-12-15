"""Resend candidate. No live transport is installed before qualification."""

from base64 import b64decode, urlsafe_b64decode
from datetime import datetime, UTC
from hashlib import sha256
from hmac import compare_digest, digest
import json

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.modules.hosted_admin.infrastructure.provision_ready import invitation_aad


def unseal(key, row, *, payload=None):
    raw = urlsafe_b64decode(row.sealed_payload if payload is None else payload)
    shared = key.exchange(X25519PublicKey.from_public_bytes(raw[:32]))
    secret = HKDF(algorithm=SHA256(), length=32, salt=None, info=b"epm/invitation/v1").derive(
        shared
    )
    token = AESGCM(secret).decrypt(raw[32:44], raw[44:], invitation_aad(row))
    if not compare_digest(sha256(token).hexdigest(), row.token_hash):
        raise ValueError("Invitation mismatch")
    return token.decode()


class Resend:
    profile = "hosted"

    def __init__(self, transport, sender, webhook_secret):
        self.transport = transport
        self.sender = sender
        self.secret = b64decode(webhook_secret.removeprefix("whsec_"), validate=True)
        if len(self.secret) < 16:
            raise ValueError("Missing verification key")

    def submit(self, row, token):
        url = f"{row.origin}/auth/start#invitation={row.invitation}&token={token}"
        body = dict(
            to=[row.recipient],
            subject="Your workspace invitation",
            text=(
                f"Sign in as {row.recipient} to your pilot workspace at {row.origin}.\n"
                f"This invitation expires {datetime.fromtimestamp(row.expires / 1000, UTC).isoformat()}.\n"
                f"Support: {row.support_contact}\n{url}"
            ),
            tags=[dict(name="dispatch", value=row.provider_key)],
        )
        body["from"] = self.sender
        result = self.transport.post(
            "/emails", headers={"Idempotency-Key": row.provider_key}, json=body, timeout=10
        )
        result.raise_for_status()
        return "accepted", result.json()["id"]

    def callback(self, headers, body, now):
        stamp = headers["svix-timestamp"]
        identifier = headers["svix-id"]
        signed = f"{identifier}.{stamp}.".encode() + body
        signature = digest(self.secret, signed, "sha256")
        if (
            len(body) > 65536
            or abs(now // 1000 - int(stamp)) > 300
            or not any(
                compare_digest(signature, b64decode(v[3:], validate=True))
                for v in headers["svix-signature"].split()
                if v.startswith("v1,")
            )
        ):
            raise ValueError("Invalid notification")
        event = json.loads(body)
        status = {
            "email.delivered": "delivered",
            "email.bounced": "bounced",
            "email.complained": "bounced",
            "email.failed": "failed",
        }[event["type"]]
        return (
            event["data"]["tags"]["dispatch"],
            event["data"]["email_id"],
            status,
            sha256(identifier.encode()).hexdigest(),
        )
