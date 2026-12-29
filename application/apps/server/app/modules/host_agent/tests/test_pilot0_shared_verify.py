"""Focused tests for Pilot 0 / H07 live shared-runtime nftables verification."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.modules.host_agent.application.dispatch import HostAgentDenied, HostAgentUnavailable
from app.modules.host_agent.infrastructure.network_firewall import (
    TABLE,
    expected,
    firewall_document,
)
from app.modules.host_agent.infrastructure.network_policy import (
    NetworkSettings,
    SharedIdentityNetwork,
)
from app.modules.host_agent.infrastructure.pilot0_shared_verify import (
    load_registered_pilot0_operators,
    pilot0_operator_rules,
    verify_firewall_with_pilot0_operators,
)


def _settings() -> NetworkSettings:
    return NetworkSettings(
        ipv4_pool="10.246.0.0/16",
        ipv6_pool="fd47:6570:7000::/48",
        first_project=1001,
        gateway_uid=999,
        tunnel_uid=997,
        proxy_uid=995,
        gateway_port=8080,
        proxy_port=1080,
        shared_identity=SharedIdentityNetwork(
            endpoint_id="83696720-9525-4fae-8cd6-0a4841a9af99",
            ipv4="10.247.250.0/30",
            ipv6="fd47:6570:7100::/64",
            proxy_uid=967,
            proxy_port=18081,
        ),
    )


def _inject_chain_prefix(base_entries: list[dict], extra_rules: tuple[dict, ...]) -> list[dict]:
    fixed = [e for e in base_entries if "rule" not in e]
    chains = [e["chain"]["name"] for e in fixed if "chain" in e]
    out: list[dict] = list(fixed)
    for chain in chains:
        out.extend(r for r in extra_rules if r["rule"]["chain"] == chain)
        out.extend(e for e in base_entries if "rule" in e and e["rule"]["chain"] == chain)
    return out


def test_load_registered_pilot0_operators_validates_entries(tmp_path: Path) -> None:
    reg = tmp_path / "registry.json"
    reg.write_text(
        json.dumps({"operators": {"demo-a": {"slot": 1, "ip": "10.248.1.2"}}}),
        encoding="utf-8",
    )
    ops = load_registered_pilot0_operators(reg)
    assert ops == ({"slot": 1, "gw": "10.248.1.1", "ip": "10.248.1.2"},)

    # Mismatched IP fails closed
    reg.write_text(
        json.dumps({"operators": {"demo-a": {"slot": 1, "ip": "10.248.2.2"}}}),
        encoding="utf-8",
    )
    with pytest.raises(HostAgentDenied):
        load_registered_pilot0_operators(reg)


def test_verify_firewall_accepts_exact_registered_pilot0_rules() -> None:
    settings = _settings()
    base = expected(firewall_document((), settings))
    ops = ({"slot": 1, "gw": "10.248.1.1", "ip": "10.248.1.2"},)
    actual = _inject_chain_prefix(base, pilot0_operator_rules(ops, settings.gateway_uid))
    verify_firewall_with_pilot0_operators(actual, base, ops, settings.gateway_uid)


def test_verify_firewall_rejects_unauthorized_extra_rule() -> None:
    settings = _settings()
    base = expected(firewall_document((), settings))
    ops = ({"slot": 1, "gw": "10.248.1.1", "ip": "10.248.1.2"},)
    rogue = {
        "rule": {
            "family": "inet",
            "table": TABLE,
            "chain": "output",
            "expr": [{"accept": None}],
        }
    }
    actual = _inject_chain_prefix(base, (*pilot0_operator_rules(ops, settings.gateway_uid), rogue))
    with pytest.raises(HostAgentUnavailable):
        verify_firewall_with_pilot0_operators(actual, base, ops, settings.gateway_uid)


def test_verify_firewall_rejects_wrong_gateway_uid() -> None:
    settings = _settings()
    base = expected(firewall_document((), settings))
    ops = ({"slot": 1, "gw": "10.248.1.1", "ip": "10.248.1.2"},)
    actual = _inject_chain_prefix(base, pilot0_operator_rules(ops, 995))
    with pytest.raises(HostAgentUnavailable):
        verify_firewall_with_pilot0_operators(actual, base, ops, settings.gateway_uid)
