"""Verify shared Admin runtime when Pilot 0 / H07 operator nftables rules are active.

`run_identity.py` calls `service_runtime verify-shared` before inserting per-operator
10.248.<slot>.x accept rules into `inet epm_h02`. Once live operators from
`/etc/epm/pilot0-operators/registry.json` are published, `network_firewall.verify()`
rejects those legitimate rules. This module verifies the identical shared-identity
invariants while strictly accounting for ONLY the exact registered Pilot 0 rules.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from app.modules.host_agent.application.dispatch import HostAgentDenied, HostAgentUnavailable
from app.modules.host_agent.infrastructure.network_firewall import (
    TABLE,
    expected,
    firewall_document,
    normalized,
)
from app.modules.host_agent.infrastructure.network_policy import bridge
from app.modules.host_agent.infrastructure.network_prerequisites import HostNetworkPrerequisites
from app.modules.host_agent.infrastructure.service_runtime import ServiceRuntime, load_inputs
from app.modules.host_agent.infrastructure.shared_identity_registration import (
    owning_login_origin,
    probe_as_gateway,
    verify_running_container,
)

DEFAULT_PILOT0_REGISTRY = Path("/etc/epm/pilot0-operators/registry.json")


def load_registered_pilot0_operators(registry_path: Path) -> tuple[dict[str, Any], ...]:
    """Load registered Pilot 0 / H07 operator entries from registry.json."""
    if not registry_path.is_file():
        return ()
    raw = json.loads(registry_path.read_text(encoding="utf-8"))
    operators = raw.get("operators")
    if not isinstance(operators, dict):
        raise HostAgentDenied()
    result: list[dict[str, Any]] = []
    for entry in operators.values():
        if not isinstance(entry, dict):
            raise HostAgentDenied()
        slot = entry.get("slot")
        ip = entry.get("ip")
        if not isinstance(slot, int) or isinstance(slot, bool) or not (1 <= slot <= 254):
            raise HostAgentDenied()
        expected_ip = f"10.248.{slot}.2"
        if ip != expected_ip:
            raise HostAgentDenied()
        result.append({"slot": slot, "gw": f"10.248.{slot}.1", "ip": expected_ip})
    return tuple(result)


def pilot0_operator_rules(
    operators: tuple[dict[str, Any], ...], gateway_uid: int
) -> tuple[dict[str, Any], ...]:
    """Build exact normalized nftables accept rules inserted by run_identity/launch_operator."""
    rules: list[dict[str, Any]] = []
    for op in operators:
        gw = str(op["gw"])
        ip = str(op["ip"])
        rules.append(
            {
                "rule": {
                    "family": "inet",
                    "table": TABLE,
                    "chain": "input",
                    "expr": [
                        {
                            "match": {
                                "op": "in",
                                "left": {"ct": {"key": "state"}},
                                "right": "established",
                            }
                        },
                        {
                            "match": {
                                "op": "==",
                                "left": {"payload": {"protocol": "ip", "field": "saddr"}},
                                "right": ip,
                            }
                        },
                        {
                            "match": {
                                "op": "==",
                                "left": {"payload": {"protocol": "ip", "field": "daddr"}},
                                "right": gw,
                            }
                        },
                        {
                            "match": {
                                "op": "==",
                                "left": {"payload": {"protocol": "tcp", "field": "sport"}},
                                "right": 8000,
                            }
                        },
                        {"accept": None},
                    ],
                }
            }
        )
        rules.append(
            {
                "rule": {
                    "family": "inet",
                    "table": TABLE,
                    "chain": "output",
                    "expr": [
                        {
                            "match": {
                                "op": "==",
                                "left": {"meta": {"key": "skuid"}},
                                "right": gateway_uid,
                            }
                        },
                        {
                            "match": {
                                "op": "==",
                                "left": {"payload": {"protocol": "ip", "field": "saddr"}},
                                "right": gw,
                            }
                        },
                        {
                            "match": {
                                "op": "==",
                                "left": {"payload": {"protocol": "ip", "field": "daddr"}},
                                "right": ip,
                            }
                        },
                        {
                            "match": {
                                "op": "==",
                                "left": {"payload": {"protocol": "tcp", "field": "dport"}},
                                "right": 8000,
                            }
                        },
                        {"accept": None},
                    ],
                }
            }
        )
    return tuple(rules)


def _strip_expected_prefix_rules(
    actual_chain_rules: list[dict[str, Any]],
    allowed_rules: tuple[dict[str, Any], ...],
) -> list[dict[str, Any]]:
    """Strip ONLY exact allowed Pilot 0 rules from the head of a chain before base rules."""
    allowed_set = {json.dumps(rule, sort_keys=True) for rule in allowed_rules}
    idx = 0
    while idx < len(actual_chain_rules):
        serialized = json.dumps(actual_chain_rules[idx], sort_keys=True)
        if serialized not in allowed_set:
            break
        idx += 1
    return actual_chain_rules[idx:]


def verify_firewall_with_pilot0_operators(
    actual_normalized: list[dict[str, Any]],
    base_expected: list[dict[str, Any]],
    operators: tuple[dict[str, Any], ...],
    gateway_uid: int,
) -> None:
    """Assert inet epm_h02 matches base firewall plus ONLY registered Pilot 0 rules."""
    if not operators:
        raise HostAgentUnavailable()
    allowed = pilot0_operator_rules(operators, gateway_uid)
    allowed_by_chain = {
        "input": tuple(r for r in allowed if r["rule"]["chain"] == "input"),
        "output": tuple(r for r in allowed if r["rule"]["chain"] == "output"),
    }
    fixed = [entry for entry in actual_normalized if "rule" not in entry]
    chains = [entry["chain"]["name"] for entry in fixed if "chain" in entry]
    stripped: list[dict[str, Any]] = list(fixed)
    for chain in chains:
        chain_rules = [
            entry
            for entry in actual_normalized
            if "rule" in entry and entry["rule"]["chain"] == chain
        ]
        if chain in allowed_by_chain:
            chain_rules = _strip_expected_prefix_rules(chain_rules, allowed_by_chain[chain])
        stripped.extend(chain_rules)
    if stripped != base_expected:
        raise HostAgentUnavailable()


def verify_shared_with_pilot0_registry(
    services_config: Path,
    registry_path: Path = DEFAULT_PILOT0_REGISTRY,
) -> None:
    """Verify shared Admin runtime + strict nftables accounting for Pilot 0 operators."""
    inputs = load_inputs(services_config)
    if Path(inputs.layout.config) != services_config:
        raise HostAgentDenied()
    pilot0_ops = load_registered_pilot0_operators(registry_path)
    if not pilot0_ops:
        raise HostAgentUnavailable()
    runtime = ServiceRuntime(inputs)
    inventory = runtime.inventory()
    with inventory.exclusive():
        sources = runtime.registered_sources(inventory)
        if sources is None or sources.shared is None:
            raise HostAgentUnavailable()
        shared_reg = sources.shared
        shared_settings = inputs.network.shared_identity
        if (
            shared_settings is None
            or shared_settings.endpoint_id != shared_reg.registration.manifest.private_endpoint_id
        ):
            raise HostAgentDenied()
        target = shared_settings.bridge()
        inv_ops = tuple(
            bridge(row, inputs.network) for row in inventory.network_projection().records
        )
        HostNetworkPrerequisites(runtime.engine, inputs.network).verify(inv_ops)
        runtime.firewall.prerequisites()
        actual = normalized(runtime.firewall._run(["list", "table", "inet", TABLE]))
        base_expected = expected(firewall_document(inv_ops, inputs.network))
        verify_firewall_with_pilot0_operators(
            actual, base_expected, pilot0_ops, inputs.network.gateway_uid
        )
        verify_running_container(runtime.engine, target, shared_reg.registration)
        login_origin = owning_login_origin(
            shared_reg.registration.admin_database,
            inventory.identity.deployment_id,
            shared_reg.registration.runtime_uid,
        )
        if login_origin != shared_reg.registration.manifest.central_origin:
            raise HostAgentDenied()
        probe_as_gateway(shared_reg.registration, target, inputs.network.gateway_uid)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--registry", type=Path, default=DEFAULT_PILOT0_REGISTRY)
    args = parser.parse_args(argv)
    if os.geteuid() != 0:
        parser.exit(3, "The protected host service is unavailable.\n")
    try:
        verify_shared_with_pilot0_registry(args.config, args.registry)
    except Exception:
        parser.exit(3, "Host ingress requires attention.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
