"""Tests for the hosted feedback setup wizard and synthetic verification helper."""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
import shlex
import subprocess
import sys

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import verify_feedback_delivery as feedback  # noqa: E402

WIZARD = SCRIPTS / "epm-feedback-setup.sh"
ROLLOUT_WIZARD = SCRIPTS / "epm-pilot0-rollout.sh"

SAMPLE_URL = "https://script.google.com/macros/s/AKfycbxSampleDeployment123/exec"
SAMPLE_KEY = "a" * 64
SAMPLE_EMAIL = "support@example.com"
EXPECTED_PROBES = 5
TIMESTAMP_WINDOW_SECONDS = 120
FEEDBACK_ID_LEN = 32


def wizard_functions() -> str:
    return WIZARD.read_text(encoding="utf-8").rsplit('\nmain "$@"', 1)[0]


def run_shell(body: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "-c", wizard_functions() + "\n" + body],
        capture_output=True,
        text=True,
        check=False,
    )


def test_syntax_help_library_match_and_noninteractive_guard() -> None:
    subprocess.run(["bash", "-n", str(WIZARD)], check=True)
    assert (
        WIZARD.read_text(encoding="utf-8").split("# STAGES:")[0]
        == ROLLOUT_WIZARD.read_text(encoding="utf-8").split("# STAGES:")[0]
    )

    for flag in ("--help", "-h"):
        res = subprocess.run(
            ["bash", str(WIZARD), flag], capture_output=True, text=True, check=False
        )
        assert res.returncode == 0
        assert "Usage:" in res.stdout
        assert "setup" in res.stdout
        assert "verify" in res.stdout

    non_tty = subprocess.run(["bash", str(WIZARD)], capture_output=True, text=True, check=False)
    assert non_tty.returncode != 0
    assert "Stopped:" in non_tty.stderr


@pytest.mark.parametrize(
    "url,ok",
    [
        (SAMPLE_URL, True),
        ("https://script.google.com/macros/s/abc_123-XYZ/exec", True),
        ("http://script.google.com/macros/s/abc/exec", False),
        ("https://script.google.com/macros/s/abc/dev", False),
        ("https://evil.example/macros/s/abc/exec", False),
    ],
)
def test_valid_script_url(url: str, ok: bool) -> None:
    assert (run_shell(f"valid_script_url {shlex.quote(url)}").returncode == 0) is ok


@pytest.mark.parametrize(
    "value,ok",
    [
        ("support@example.com", True),
        ("dctech92130@gmail.com", True),
        ("not-an-email", False),
        ("a b@example.com", False),
    ],
)
def test_valid_email(value: str, ok: bool) -> None:
    assert (run_shell(f"valid_email {shlex.quote(value)}").returncode == 0) is ok


@pytest.mark.parametrize(
    "value,ok",
    [
        ("x" * 32, True),
        ("x" * 64, True),
        ("short", False),
        ("x" * 31, False),
    ],
)
def test_valid_signing_key(value: str, ok: bool) -> None:
    assert (run_shell(f"valid_signing_key {shlex.quote(value)}").returncode == 0) is ok


def test_run_apps_script_probe_simulates_code_gs_contract() -> None:
    stored: dict[str, str] = {}
    fixed_now = 1_800_000_000

    def fake_apps_script(_url: str, body: bytes) -> dict[str, object]:
        env = json.loads(body.decode("utf-8"))
        sent_at = env["sentAt"]
        payload_str = env["payload"]
        signature = env["signature"]
        expected_sig = hmac.new(
            SAMPLE_KEY.encode("utf-8"),
            f"{sent_at}.{payload_str}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        if abs(fixed_now - sent_at) > TIMESTAMP_WINDOW_SECONDS or not hmac.compare_digest(
            signature, expected_sig
        ):
            return {"state": "denied"}
        item = json.loads(payload_str)
        digest = hashlib.sha256(payload_str.encode("utf-8")).hexdigest()
        if item["id"] in stored:
            if stored[item["id"]] == digest:
                return {"state": "accepted", "id": item["id"]}
            return {"state": "conflict"}
        stored[item["id"]] = digest
        return {"state": "accepted", "id": item["id"]}

    feedback_id, checks = feedback.run_apps_script_probe(
        url=SAMPLE_URL,
        secret=SAMPLE_KEY,
        recipient=SAMPLE_EMAIL,
        poster=fake_apps_script,
        now_fn=lambda: fixed_now,
    )
    assert len(feedback_id) == FEEDBACK_ID_LEN
    assert len(checks) == EXPECTED_PROBES
    assert all(c.passed for c in checks), checks


def test_validate_inputs_rejects_bad_url_and_short_key() -> None:
    with pytest.raises(ValueError, match="EPM_FEEDBACK_SCRIPT_URL"):
        feedback.validate_inputs("https://example.com/exec", SAMPLE_KEY, SAMPLE_EMAIL)
    with pytest.raises(ValueError, match="EPM_FEEDBACK_SIGNING_KEY"):
        feedback.validate_inputs(SAMPLE_URL, "too-short", SAMPLE_EMAIL)
