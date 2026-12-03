"""Synthetic verification & keygen helper for hosted Operator feedback delivery.

Exercises application/deploy/feedback/Code.gs and /api/operator/feedback without
printing or logging signing keys, Sheet IDs, or private reply emails.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import hmac
import json
import os
import re
import secrets
from typing import override
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

SCRIPT_URL_RE = re.compile(r"^https://script\.google\.com/macros/s/[A-Za-z0-9_-]+/exec$")
MIN_SIGNING_KEY_LEN = 32
STALE_OFFSET_SECONDS = 300
HTTP_CLIENT_REJECT_MIN = 400
HTTP_CLIENT_REJECT_MAX = 499


class _GoogleContentRedirect(HTTPRedirectHandler):
    """Follow at most one Google Apps Script redirect as a fresh GET without body."""

    @override
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if (
            code in {302, 303}
            and target.scheme == "https"
            and target.netloc == "script.googleusercontent.com"
            and req.full_url.startswith("https://script.google.com/")
        ):
            return Request(newurl, method="GET")
        return None


@dataclass(frozen=True)
class ProbeCheck:
    name: str
    passed: bool
    detail: str


def sign_value(secret: str, value: str) -> str:
    return hmac.new(secret.encode("utf-8"), value.encode("utf-8"), hashlib.sha256).hexdigest()


def build_signed_envelope(
    *,
    secret: str,
    payload: dict[str, object],
    sent_at: int | None = None,
    signature_override: str | None = None,
) -> bytes:
    content = json.dumps(payload, separators=(",", ":"), ensure_ascii=True)
    stamp = int(datetime.now(UTC).timestamp()) if sent_at is None else sent_at
    sig = (
        signature_override
        if signature_override is not None
        else sign_value(secret, f"{stamp}.{content}")
    )
    return json.dumps({"sentAt": stamp, "payload": content, "signature": sig}).encode("utf-8")


def post_apps_script(url: str, body: bytes, *, timeout: float = 15.0) -> dict[str, object] | None:
    req = Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with build_opener(_GoogleContentRedirect()).open(req, timeout=timeout) as resp:
            raw = resp.read(4096)
            data = json.loads(raw)
            return data if isinstance(data, dict) else None
    except HTTPError, URLError, TimeoutError, ValueError, OSError:
        return None


def validate_inputs(url: str, secret: str, recipient: str) -> None:
    if not SCRIPT_URL_RE.fullmatch(url):
        raise ValueError(
            "EPM_FEEDBACK_SCRIPT_URL must match https://script.google.com/macros/s/.../exec"
        )
    if len(secret) < MIN_SIGNING_KEY_LEN:
        raise ValueError("EPM_FEEDBACK_SIGNING_KEY must be at least 32 characters.")
    if "@" not in recipient or any(ch.isspace() for ch in recipient):
        raise ValueError("EPM_FEEDBACK_ALERT_EMAIL must be a valid email address.")


def _state_detail(res: object) -> str:
    return f"state={res.get('state') if isinstance(res, dict) else 'error'}"


def run_apps_script_probe(
    *,
    url: str,
    secret: str,
    recipient: str,
    poster=post_apps_script,
    now_fn=None,
) -> tuple[str, list[ProbeCheck]]:
    """Run README Step 6 synthetic checks against the Apps Script /exec endpoint."""
    validate_inputs(url, secret, recipient)
    now = int(datetime.now(UTC).timestamp()) if now_fn is None else int(now_fn())
    submission_id = str(uuid4())
    operator_ref = "synthetic-probe-operator"
    feedback_id = sign_value(secret, f"feedback:{operator_ref}:{submission_id}")[:32]
    actor_hash = sign_value(secret, f"feedback-actor:{operator_ref}")[:32]

    base_payload: dict[str, object] = {
        "id": feedback_id,
        "actor": actor_hash,
        "category": "other",
        "message": f"Synthetic feedback integration check ({submission_id[:8]}).",
        "pageUrl": "https://demo-a.epmdemo.xyz/settings",
        "section": "settings",
        "recipient": recipient,
    }

    checks: list[ProbeCheck] = []

    # 1. Valid signed submission
    res_ok = poster(url, build_signed_envelope(secret=secret, payload=base_payload, sent_at=now))
    ok_accepted = (
        isinstance(res_ok, dict)
        and res_ok.get("state") == "accepted"
        and res_ok.get("id") == feedback_id
    )
    checks.append(
        ProbeCheck(
            name="valid_submission",
            passed=ok_accepted,
            detail=f"state={res_ok.get('state') if isinstance(res_ok, dict) else 'error'}",
        )
    )

    # 2. Idempotent replay (exact same id + payload)
    res_replay = poster(
        url, build_signed_envelope(secret=secret, payload=base_payload, sent_at=now)
    )
    replay_ok = (
        isinstance(res_replay, dict)
        and res_replay.get("state") == "accepted"
        and res_replay.get("id") == feedback_id
    )
    checks.append(
        ProbeCheck(
            name="idempotent_replay",
            passed=replay_ok,
            detail=f"state={res_replay.get('state') if isinstance(res_replay, dict) else 'error'}",
        )
    )

    # 3. Conflict (same id, modified message)
    conflict_payload = {
        **base_payload,
        "message": f"Modified conflict check ({submission_id[:8]}).",
    }
    res_conflict = poster(
        url, build_signed_envelope(secret=secret, payload=conflict_payload, sent_at=now)
    )
    conflict_ok = isinstance(res_conflict, dict) and res_conflict.get("state") == "conflict"
    checks.append(
        ProbeCheck(
            name="conflict_detection",
            passed=conflict_ok,
            detail=_state_detail(res_conflict),
        )
    )

    # 4. Invalid signature rejected
    bad_sig = "0" * 64
    res_bad_sig = poster(
        url,
        build_signed_envelope(
            secret=secret, payload=base_payload, sent_at=now, signature_override=bad_sig
        ),
    )
    bad_sig_ok = isinstance(res_bad_sig, dict) and res_bad_sig.get("state") == "denied"
    checks.append(
        ProbeCheck(
            name="invalid_signature_denied",
            passed=bad_sig_ok,
            detail=_state_detail(res_bad_sig),
        )
    )

    # 5. Stale timestamp (> 120s) rejected
    res_stale = poster(
        url,
        build_signed_envelope(
            secret=secret, payload=base_payload, sent_at=now - STALE_OFFSET_SECONDS
        ),
    )
    stale_ok = isinstance(res_stale, dict) and res_stale.get("state") == "denied"
    checks.append(
        ProbeCheck(
            name="stale_timestamp_denied",
            passed=stale_ok,
            detail=f"state={res_stale.get('state') if isinstance(res_stale, dict) else 'error'}",
        )
    )

    return feedback_id, checks


def probe_operator_boundary(origin: str, *, timeout: float = 10.0) -> list[ProbeCheck]:
    """Verify anonymous/missing-CSRF/wrong-origin POST fails closed on /api/operator/feedback."""
    clean_origin = origin.rstrip("/")
    parsed = urlsplit(clean_origin)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"Invalid operator origin: {origin}")

    endpoint = f"{clean_origin}/api/operator/feedback"
    checks: list[ProbeCheck] = []

    def _status(req: Request) -> int:
        try:
            with build_opener().open(req, timeout=timeout) as resp:
                return int(resp.status)
        except HTTPError as err:
            return int(err.code)

    body = json.dumps(
        {"submissionId": str(uuid4()), "category": "other", "message": "probe"}
    ).encode("utf-8")

    no_csrf_code = _status(
        Request(endpoint, data=body, headers={"Content-Type": "application/json"}, method="POST")
    )
    checks.append(
        ProbeCheck(
            name="operator_post_missing_session_or_csrf",
            passed=HTTP_CLIENT_REJECT_MIN <= no_csrf_code <= HTTP_CLIENT_REJECT_MAX,
            detail=f"HTTP {no_csrf_code}",
        )
    )

    wrong_origin_code = _status(
        Request(
            endpoint,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Origin": "https://evil.example",
            },
            method="POST",
        )
    )
    checks.append(
        ProbeCheck(
            name="operator_post_wrong_origin",
            passed=HTTP_CLIENT_REJECT_MIN <= wrong_origin_code <= HTTP_CLIENT_REJECT_MAX,
            detail=f"HTTP {wrong_origin_code}",
        )
    )
    return checks


def _print_checks(checks: list[ProbeCheck], *, feedback_id: str | None = None) -> int:
    if feedback_id:
        print(f"Synthetic Feedback ID: {feedback_id}")
    all_passed = True
    for check in checks:
        mark = "PASS" if check.passed else "FAIL"
        print(f"  [{mark}] {check.name}: {check.detail}")
        if not check.passed:
            all_passed = False
    return 0 if all_passed else 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("keygen", help="Generate a 64-hex (256-bit) feedback signing key")

    probe_cmd = sub.add_parser("probe", help="Run synthetic checks against Apps Script /exec URL")
    probe_cmd.add_argument("--url", default=os.environ.get("EPM_FEEDBACK_SCRIPT_URL", ""))
    probe_cmd.add_argument("--recipient", default=os.environ.get("EPM_FEEDBACK_ALERT_EMAIL", ""))

    op_cmd = sub.add_parser(
        "probe-operator", help="Check fail-closed CSRF/origin boundary on /api/operator/feedback"
    )
    op_cmd.add_argument("--origin", required=True)

    args = parser.parse_args()
    if args.command == "keygen":
        print(secrets.token_hex(32))
        return
    if args.command == "probe":
        secret = os.environ.get("EPM_FEEDBACK_SIGNING_KEY", "")
        feedback_id, checks = run_apps_script_probe(
            url=args.url,
            secret=secret,
            recipient=args.recipient,
        )
        raise SystemExit(_print_checks(checks, feedback_id=feedback_id))
    if args.command == "probe-operator":
        checks = probe_operator_boundary(args.origin)
        raise SystemExit(_print_checks(checks))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as error:
        raise SystemExit(f"Feedback verification stopped: {error}") from error
