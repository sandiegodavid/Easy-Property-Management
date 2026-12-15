"""Local-only state and fault-injection controls for containerized Operator testing.

Strictly scoped to `application/deploy/hosted-mvp/local-test/` and disabled unless
`EPM_LOCAL_TEST_CONTROLS=1`. Production entrypoints never import or mount this module.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
import json
from pathlib import Path
from threading import RLock
from typing import Any
from urllib.parse import parse_qsl, urlencode

VALID_GATE_STATES = frozenset(
    {
        "ready",
        "workspace_missing",
        "workspace_busy",
        "workspace_invalid",
        "workspace_migration_required",
    }
)
VALID_HTTP_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "*"})
VALID_FAULT_MODES = frozenset({"status", "drop_after_commit"})
VALID_MAINTENANCE_STATES = frozenset({"announced", "in_progress", "clear"})
VALID_PROTECTION_STATUSES = frozenset({"protected", "degraded", "unavailable"})
MAX_FAULT_RULES = 16
MAX_PAGE_SIZE_OVERRIDES = 32
MAX_PAGE_SIZE = 500
MIN_FAULT_STATUS = 400
MAX_FAULT_STATUS = 599

RECOVERY_ALLOWED_API_PREFIXES = (
    "/api/hosted/recovery/",
    "/api/hosted/settings",
    "/api/hosted/security/",
    "/api/hosted/session",
)


@dataclass
class FaultRule:
    method: str
    path: str
    mode: str
    status: int = 503
    body: dict[str, Any] | None = None
    remaining: int | None = 1
    triggered_count: int = 0

    def matches(self, method: str, path: str) -> bool:
        if self.remaining is not None and self.remaining <= 0:
            return False
        if self.method != "*" and self.method != method.upper():
            return False
        return fnmatchcase(path, self.path)

    def to_dict(self) -> dict[str, Any]:
        return {
            "method": self.method,
            "path": self.path,
            "mode": self.mode,
            "status": self.status,
            "body": self.body,
            "remaining": self.remaining,
            "triggeredCount": self.triggered_count,
        }


@dataclass
class LocalTestState:
    workspace_gate_state: str = "ready"
    can_write: bool | None = None
    preferences_unavailable: bool = False
    recovery_mode: bool = False
    storage_usage_override: dict[str, Any] | None = None
    protection_override: dict[str, Any] | None = None
    runtime_epoch_bump: int = 0
    page_size_overrides: dict[str, int] = field(default_factory=dict)
    page_size_triggered: dict[str, int] = field(default_factory=dict)
    degraded_modules: list[dict[str, str]] = field(default_factory=list)
    fault_rules: list[FaultRule] = field(default_factory=list)


def _split_pattern(pattern: str) -> tuple[str, list[tuple[str, str]]]:
    path_part, sep, query_part = pattern.partition("?")
    query_pairs = parse_qsl(query_part, keep_blank_values=True) if sep else []
    return path_part, query_pairs


def _validate_page_size_overrides(raw: Any) -> dict[str, int]:
    if not isinstance(raw, dict):
        raise ValueError("pageSizeOverrides must be a JSON object.")
    if len(raw) > MAX_PAGE_SIZE_OVERRIDES:
        raise ValueError(f"pageSizeOverrides supports at most {MAX_PAGE_SIZE_OVERRIDES} rules.")
    cleaned: dict[str, int] = {}
    for key, val in raw.items():
        if not isinstance(key, str) or not key.startswith("/api/"):
            raise ValueError(f"Invalid pageSizeOverrides key: {key!r} (must start with '/api/').")
        if isinstance(val, bool) or not isinstance(val, int) or val < 1 or val > MAX_PAGE_SIZE:
            raise ValueError(
                f"Invalid pageSizeOverrides value for {key!r}: "
                f"must be an integer between 1 and {MAX_PAGE_SIZE}."
            )
        cleaned[key] = val
    return cleaned


def _validate_storage_override(raw: Any) -> dict[str, Any] | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("storageUsageOverride must be an object or null.")
    allowed = {"usedPercent", "logicalBytes", "usableBytes"}
    unknown = set(raw) - allowed
    if unknown:
        raise ValueError(f"Unknown storageUsageOverride keys: {sorted(unknown)}")
    for key, val in raw.items():
        if isinstance(val, bool) or not isinstance(val, (int, float)) or val < 0:
            raise ValueError(f"storageUsageOverride.{key} must be a non-negative number.")
    return dict(raw)


def _validate_protection_override(raw: Any) -> dict[str, Any] | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("protectionOverride must be an object or null.")
    status = raw.get("status")
    if status not in VALID_PROTECTION_STATUSES:
        raise ValueError(
            f"protectionOverride.status must be one of {sorted(VALID_PROTECTION_STATUSES)}."
        )
    allowed = {"status", "state", "reason", "pointAgeMs"}
    unknown = set(raw) - allowed
    if unknown:
        raise ValueError(f"Unknown protectionOverride keys: {sorted(unknown)}")
    return dict(raw)


def _parse_fault_rule(raw: Any) -> FaultRule:
    if not isinstance(raw, dict):
        raise ValueError("Each fault rule must be a JSON object.")
    method = str(raw.get("method", "GET")).upper()
    if method not in VALID_HTTP_METHODS:
        raise ValueError(f"Unsupported fault HTTP method: {method!r}.")
    path = raw.get("path")
    if not isinstance(path, str) or not path.startswith("/api/"):
        raise ValueError("Fault rule path must be a string starting with '/api/'.")
    mode = str(raw.get("mode", "status"))
    if mode not in VALID_FAULT_MODES:
        raise ValueError(f"Fault mode must be one of {sorted(VALID_FAULT_MODES)}.")
    status = raw.get("status", 503 if mode == "status" else 502)
    if (
        isinstance(status, bool)
        or not isinstance(status, int)
        or not (MIN_FAULT_STATUS <= status <= MAX_FAULT_STATUS)
    ):
        raise ValueError(
            f"Fault status must be an integer between {MIN_FAULT_STATUS} and {MAX_FAULT_STATUS}."
        )
    body = raw.get("body")
    if body is not None and not isinstance(body, dict):
        raise ValueError("Fault body must be a JSON object or null.")
    once = raw.get("once", True)
    if not isinstance(once, bool):
        raise ValueError("Fault 'once' flag must be a boolean.")
    remaining: int | None = 1 if once else None
    if "remaining" in raw:
        rem = raw["remaining"]
        if rem is not None and (isinstance(rem, bool) or not isinstance(rem, int) or rem < 1):
            raise ValueError("Fault 'remaining' must be a positive integer or null.")
        remaining = rem
    return FaultRule(
        method=method,
        path=path,
        mode=mode,
        status=status,
        body=body,
        remaining=remaining,
    )


def _validate_gate_state(value: Any) -> str:
    if value not in VALID_GATE_STATES:
        raise ValueError(f"workspaceGateState must be one of {sorted(VALID_GATE_STATES)}.")
    return value


def _validate_optional_bool(value: Any) -> bool | None:
    if value is not None and not isinstance(value, bool):
        raise ValueError("canWrite must be a boolean or null.")
    return value


def _validate_bool(name: str) -> Callable[[Any], bool]:
    def _check(value: Any) -> bool:
        if not isinstance(value, bool):
            raise ValueError(f"{name} must be a boolean.")
        return value

    return _check


def _validate_degraded_modules(raw: Any) -> list[dict[str, str]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("degradedModules must be a list of objects.")
    cleaned: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("Each degradedModules entry must be a JSON object.")
        module = str(item.get("module", "")).strip()
        label = str(item.get("label", module)).strip()
        access_mode = str(item.get("accessMode", "read_only"))
        support_ref = str(item.get("supportReference", "local-test-degraded")).strip()
        if not module or access_mode not in {"read_only", "blocked"}:
            raise ValueError(
                "degradedModules entry requires module and accessMode (read_only|blocked)."
            )
        cleaned.append(
            {
                "module": module,
                "label": label or module,
                "accessMode": access_mode,
                "supportReference": support_ref or "local-test-degraded",
            }
        )
    return cleaned


_STATE_VALIDATORS: dict[str, Callable[[Any], Any]] = {
    "workspaceGateState": _validate_gate_state,
    "canWrite": _validate_optional_bool,
    "preferencesUnavailable": _validate_bool("preferencesUnavailable"),
    "recoveryMode": _validate_bool("recoveryMode"),
    "bumpRuntimeEpoch": _validate_bool("bumpRuntimeEpoch"),
    "storageUsageOverride": _validate_storage_override,
    "protectionOverride": _validate_protection_override,
    "pageSizeOverrides": _validate_page_size_overrides,
    "degradedModules": _validate_degraded_modules,
}


def _validate_state_patch(patch: Any) -> dict[str, Any]:
    if not isinstance(patch, dict):
        raise ValueError("State patch must be a JSON object.")
    unknown = set(patch) - set(_STATE_VALIDATORS)
    if unknown:
        raise ValueError(f"Unknown state fields: {sorted(unknown)}")
    return {key: _STATE_VALIDATORS[key](value) for key, value in patch.items()}


def _clamp_query_pairs(
    pairs: list[tuple[str, str]], path: str, matched_limit: int
) -> list[tuple[str, str]]:
    updated: list[tuple[str, str]] = []
    found_param = False
    for key, val in pairs:
        if key in {"limit", "pageSize"}:
            found_param = True
            try:
                current = int(val)
                clamped = min(current, matched_limit) if current > 0 else matched_limit
            except ValueError:
                clamped = matched_limit
            updated.append((key, str(clamped)))
        else:
            updated.append((key, val))
    if not found_param:
        param_name = (
            "pageSize"
            if path.startswith(("/api/maintenance-issues", "/api/leases/directory"))
            else "limit"
        )
        updated.append((param_name, str(matched_limit)))
    return updated


class LocalTestController:
    """Thread-safe controller backing `/__local__/test/*` endpoints and ASGI interception."""

    def __init__(
        self,
        *,
        maintenance_path: Path,
        clock: Callable[[], int],
        capture_backup: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        catalog_summary: Callable[[], dict[str, Any]] | None = None,
        mint_step_up: Callable[[str | None, str | None, str | None], tuple[str, str]] | None = None,
    ) -> None:
        self._lock = RLock()
        self._state = LocalTestState()
        self._maintenance_path = maintenance_path
        self._clock = clock
        self._capture_backup = capture_backup
        self._catalog_summary = catalog_summary
        self._mint_step_up = mint_step_up

    @property
    def recovery_mode(self) -> bool:
        with self._lock:
            return self._state.recovery_mode

    @property
    def storage_usage_override(self) -> dict[str, Any] | None:
        with self._lock:
            return (
                dict(self._state.storage_usage_override)
                if self._state.storage_usage_override is not None
                else None
            )

    @property
    def protection_override(self) -> dict[str, Any] | None:
        with self._lock:
            return (
                dict(self._state.protection_override)
                if self._state.protection_override is not None
                else None
            )

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            notice = None
            if self._maintenance_path.is_file():
                try:
                    notice = json.loads(self._maintenance_path.read_text(encoding="utf-8"))
                except Exception:
                    notice = {"error": "unreadable"}
            payload: dict[str, Any] = {
                "workspaceGateState": self._state.workspace_gate_state,
                "canWrite": self._state.can_write,
                "preferencesUnavailable": self._state.preferences_unavailable,
                "recoveryMode": self._state.recovery_mode,
                "storageUsageOverride": self._state.storage_usage_override,
                "protectionOverride": self._state.protection_override,
                "runtimeEpochBump": self._state.runtime_epoch_bump,
                "pageSizeOverrides": dict(self._state.page_size_overrides),
                "pageSizeTriggered": dict(self._state.page_size_triggered),
                "degradedModules": list(self._state.degraded_modules),
                "faultRules": [rule.to_dict() for rule in self._state.fault_rules],
                "maintenanceNotice": notice,
            }
        if self._catalog_summary is not None:
            payload["backupCatalog"] = self._catalog_summary()
        return payload

    def update_state(self, patch: Any) -> dict[str, Any]:
        validated = _validate_state_patch(patch)
        with self._lock:
            if "workspaceGateState" in validated:
                self._state.workspace_gate_state = validated["workspaceGateState"]
            if "canWrite" in validated:
                self._state.can_write = validated["canWrite"]
            if "preferencesUnavailable" in validated:
                self._state.preferences_unavailable = validated["preferencesUnavailable"]
            if "recoveryMode" in validated:
                self._state.recovery_mode = validated["recoveryMode"]
            if "storageUsageOverride" in validated:
                self._state.storage_usage_override = validated["storageUsageOverride"]
            if "protectionOverride" in validated:
                self._state.protection_override = validated["protectionOverride"]
            if validated.get("bumpRuntimeEpoch"):
                self._state.runtime_epoch_bump += 1
            if "pageSizeOverrides" in validated:
                self._state.page_size_overrides = validated["pageSizeOverrides"]
                self._state.page_size_triggered = {k: 0 for k in validated["pageSizeOverrides"]}
            if "degradedModules" in validated:
                self._state.degraded_modules = validated["degradedModules"]
        return self.snapshot()

    def set_maintenance(self, payload: Any) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("Maintenance payload must be a JSON object.")
        state = payload.get("state")
        if state not in VALID_MAINTENANCE_STATES:
            raise ValueError(
                f"Maintenance state must be one of {sorted(VALID_MAINTENANCE_STATES)}."
            )
        if state == "clear":
            if self._maintenance_path.exists():
                self._maintenance_path.unlink()
            return self.snapshot()

        now = self._clock()
        starts_offset = payload.get("startsAtOffsetSec", 1800 if state == "announced" else -60)
        ends_offset = payload.get("endsAtOffsetSec", 3600 if state == "announced" else 1800)
        for label, value in (
            ("startsAtOffsetSec", starts_offset),
            ("endsAtOffsetSec", ends_offset),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{label} must be a number.")
        message = payload.get(
            "message",
            (
                "Scheduled local test maintenance window."
                if state == "announced"
                else "Local test maintenance in progress."
            ),
        )
        if not isinstance(message, str) or not message.strip():
            raise ValueError("message must be a non-empty string.")
        window_start = int(now + starts_offset * 1000)
        window_end = int(now + ends_offset * 1000)
        if window_end <= window_start:
            raise ValueError("endsAtOffsetSec must be strictly greater than startsAtOffsetSec.")
        notice = {
            "active": True,
            "state": state,
            "window_start_utc": window_start,
            "window_end_utc": window_end,
            "message": message.strip(),
        }
        self._maintenance_path.parent.mkdir(parents=True, exist_ok=True)
        self._maintenance_path.write_text(json.dumps(notice, indent=2) + "\n", encoding="utf-8")
        return self.snapshot()

    def arm_faults(self, payload: Any) -> dict[str, Any]:
        if isinstance(payload, dict) and "rules" in payload:
            raw_rules = payload["rules"]
            replace = bool(payload.get("replace", False))
        elif isinstance(payload, dict):
            raw_rules = [payload]
            replace = False
        elif isinstance(payload, list):
            raw_rules = payload
            replace = False
        else:
            raise ValueError(
                "Fault payload must be a rule object, list of rules, or {rules: [...]}."
            )
        if not isinstance(raw_rules, list):
            raise ValueError("rules must be a list.")
        parsed = [_parse_fault_rule(item) for item in raw_rules]
        with self._lock:
            existing = [] if replace else list(self._state.fault_rules)
            if len(existing) + len(parsed) > MAX_FAULT_RULES:
                raise ValueError(f"At most {MAX_FAULT_RULES} armed fault rules are allowed.")
            self._state.fault_rules = existing + parsed
        return self.snapshot()

    def capture_backup(self, payload: Any) -> dict[str, Any]:
        if self._capture_backup is None:
            raise RuntimeError("Backup capture is not configured on this local server.")
        if payload is None:
            payload = {}
        if not isinstance(payload, dict):
            raise ValueError("Backup capture payload must be a JSON object.")
        return self._capture_backup(payload)

    def mint_step_up_grant(
        self, cookie_val: str | None, challenge_id: str | None, request_hash: str | None
    ) -> tuple[str, str]:
        if self._mint_step_up is None:
            raise RuntimeError("Step-up verification is not configured on this local server.")
        return self._mint_step_up(cookie_val, challenge_id, request_hash)

    def reset(self) -> dict[str, Any]:
        with self._lock:
            self._state = LocalTestState()
        if self._maintenance_path.exists():
            self._maintenance_path.unlink()
        return self.snapshot()

    def is_recovery_mode_blocked(self, path: str) -> bool:
        with self._lock:
            if not self._state.recovery_mode:
                return False
        if not path.startswith("/api/"):
            return False
        return not any(path.startswith(prefix) for prefix in RECOVERY_ALLOWED_API_PREFIXES)

    def claim_fault(self, method: str, path: str) -> FaultRule | None:
        with self._lock:
            for rule in self._state.fault_rules:
                if rule.matches(method, path):
                    rule.triggered_count += 1
                    if rule.remaining is not None:
                        rule.remaining -= 1
                    return rule
        return None

    def rewrite_query_for_page_size(self, method: str, path: str, query_string: bytes) -> bytes:
        if method.upper() != "GET" or not path.startswith("/api/"):
            return query_string
        with self._lock:
            overrides = list(self._state.page_size_overrides.items())
        if not overrides:
            return query_string

        raw_query = query_string.decode("utf-8", errors="ignore")
        pairs = parse_qsl(raw_query, keep_blank_values=True)
        query_map: dict[str, list[str]] = {}
        for k, v in pairs:
            query_map.setdefault(k, []).append(v)

        matched = next(
            (
                (pattern, limit_val)
                for pattern, limit_val in overrides
                if (split := _split_pattern(pattern))
                and fnmatchcase(path, split[0])
                and all(v in query_map.get(k, []) for k, v in split[1])
            ),
            None,
        )
        if matched is None:
            return query_string

        matched_key, matched_limit = matched
        with self._lock:
            self._state.page_size_triggered[matched_key] = (
                self._state.page_size_triggered.get(matched_key, 0) + 1
            )
        return urlencode(_clamp_query_pairs(pairs, path, matched_limit), doseq=True).encode("ascii")

    def needs_json_transform(self, method: str, path: str) -> bool:
        if method.upper() != "GET":
            return False
        with self._lock:
            if path == "/api/operator/bootstrap":
                return (
                    self._state.workspace_gate_state != "ready"
                    or self._state.can_write is not None
                    or self._state.preferences_unavailable
                    or bool(self._state.degraded_modules)
                )
            if path == "/api/operator/changes":
                return self._state.runtime_epoch_bump > 0
        return False

    def transform_json_response(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            gate = self._state.workspace_gate_state
            can_write = self._state.can_write
            prefs_unavail = self._state.preferences_unavailable
            epoch_bump = self._state.runtime_epoch_bump
            degraded = list(self._state.degraded_modules)

        out = dict(payload)
        if path == "/api/operator/bootstrap":
            if gate != "ready":
                out["state"] = "busy" if gate == "workspace_busy" else "unavailable"
                out["reasonCode"] = gate
                out["canWrite"] = False
                out["recoveryActions"] = [
                    {"kind": "api_operation", "action": "getOperatorBootstrap"}
                ]
            elif can_write is not None:
                out["canWrite"] = can_write
            if prefs_unavail:
                out["preferencesState"] = "unavailable"
                out["preferences"] = None
            if degraded:
                out["degradedModules"] = degraded
        elif path == "/api/operator/changes" and epoch_bump > 0:
            base_epoch = str(out.get("runtimeEpoch", "local"))
            out["runtimeEpoch"] = f"{base_epoch}-bump-{epoch_bump}"
        return out
