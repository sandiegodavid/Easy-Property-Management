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


class PermanentDeliveryError(Exception):
    """Deterministic provider rejection (non-retryable 4xx)."""


_TERMINAL_EVENTS = {
    "email.delivered": "delivered",
    "email.bounced": "bounced",
    "email.complained": "bounced",
    "email.failed": "failed",
}


def _matches_signature(secret, signed, header_value):
    signature = digest(secret, signed, "sha256")
    for entry in header_value.split():
        if not entry.startswith("v1,"):
            continue
        try:
            candidate = b64decode(entry[3:], validate=True)
        except ValueError:
            continue
        if compare_digest(signature, candidate):
            return True
    return False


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
        status_code = getattr(result, "status_code", 200)
        if 400 <= status_code < 500 and status_code not in (408, 429):
            raise PermanentDeliveryError(f"Provider rejected request ({status_code})")
        result.raise_for_status()
        return "accepted", result.json()["id"]

    def callback(self, headers, body, now):
        lowered = {k.lower(): v for k, v in headers.items()}
        try:
            stamp = lowered["svix-timestamp"]
            identifier = lowered["svix-id"]
            sig_header = lowered["svix-signature"]
            stamp_int = int(stamp)
        except (KeyError, ValueError) as exc:
            raise ValueError("Invalid notification") from exc
        signed = f"{identifier}.{stamp}.".encode() + body
        if (
            len(body) > 65536
            or abs(now // 1000 - stamp_int) > 300
            or not _matches_signature(self.secret, signed, sig_header)
        ):
            raise ValueError("Invalid notification")
        try:
            event = json.loads(body)
            if not isinstance(event, dict):
                raise ValueError("Invalid notification")
            event_type = event.get("type")
            if not isinstance(event_type, str):
                raise ValueError("Invalid notification")
            status = _TERMINAL_EVENTS.get(event_type)
            if status is None:
                return None
            data = event["data"]
            if not isinstance(data, dict):
                raise ValueError("Invalid notification")
            tags = data["tags"]
            if not isinstance(tags, dict):
                raise ValueError("Invalid notification")
            dispatch = tags["dispatch"]
            email_id = data["email_id"]
            if (
                not isinstance(dispatch, str)
                or not dispatch.strip()
                or not isinstance(email_id, str)
                or not email_id.strip()
            ):
                raise ValueError("Invalid notification")
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError("Invalid notification") from exc
        return (
            dispatch,
            email_id,
            status,
            sha256(identifier.encode()).hexdigest(),
        )
