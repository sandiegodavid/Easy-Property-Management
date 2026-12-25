"""Focused tests for declarative host inventory and atomic release pointers (epm-ctl PR 1)."""

from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from app.modules.host_agent.infrastructure.release_manifest import (
    ImagePin,
    ReleaseManifest,
    ReleaseManifestError,
    collect_protected_release_digests,
    load_release_manifest,
    load_target_host,
    main,
    normalize_sha256_digest,
    render_target_shell_exports,
    resolve_admin_release,
    write_release_manifest,
)

ADMIN_HEX_1 = "a" * 64
ADMIN_HEX_2 = "b" * 64
OP_HEX_1 = "c" * 64
OP_HEX_2 = "d" * 64


def _sample_manifest(
    tag: str = "pilot0-20261225-r1",
    admin_hex: str = ADMIN_HEX_1,
    op_hex: str | None = OP_HEX_1,
) -> ReleaseManifest:
    return ReleaseManifest(
        release_tag=tag,
        release_ref=f"rel:{tag}",
        created_at="2026-12-25T16:30:00Z",
        git_commit="dadd2a3f",
        admin_image=ImagePin(ref=f"epm-pilot0-admin:{tag}", digest=f"sha256:{admin_hex}"),
        operator_image=(
            ImagePin(ref=f"epm-pilot0-operator:{tag}", digest=f"sha256:{op_hex}")
            if op_hex
            else None
        ),
    )


def test_checked_in_host_inventories_validate_and_render_exports() -> None:
    pilot0 = load_target_host("pilot0")
    candidate = load_target_host("candidate")

    assert pilot0.gcp.vm == "epm-h02-host"
    assert pilot0.host.domain == "stedana.com"
    assert pilot0.rollout.require_admin_backup_before_restart is True
    assert pilot0.rollout.offer_open_claim_in_browser is False
    assert pilot0.rollout.default_sync_services is False

    assert candidate.gcp.vm == "epm-h07-candidate"
    assert candidate.host.domain == "epmdemo.xyz"
    assert candidate.rollout.require_admin_backup_before_restart is False
    assert candidate.rollout.offer_open_claim_in_browser is True
    assert candidate.rollout.default_sync_services is True

    exports = render_target_shell_exports(pilot0)
    assert "EPM_HOST_VM=epm-h02-host" in exports
    assert "EPM_HOST_DOMAIN=stedana.com" in exports
    assert "EPM_HOST_R2_RECOVERY_BUCKET=epm-hosted-recovery" in exports


def test_target_host_rejects_extra_fields_secret_keys_and_target_mismatch(tmp_path: Path) -> None:
    base = load_target_host("pilot0").model_dump(mode="json")

    mismatch = dict(base, target="candidate")
    (tmp_path / "pilot0.json").write_text(json.dumps(mismatch), encoding="utf-8")
    with pytest.raises(ReleaseManifestError, match="Target mismatch"):
        load_target_host("pilot0", hosts_dir=tmp_path)

    with_secret = dict(base, api_secret_key="nope")
    (tmp_path / "pilot0.json").write_text(json.dumps(with_secret), encoding="utf-8")
    with pytest.raises(ValueError, match="Secret-like key"):
        load_target_host("pilot0", hosts_dir=tmp_path)

    with_extra = dict(base, unknown_field="nope")
    (tmp_path / "pilot0.json").write_text(json.dumps(with_extra), encoding="utf-8")
    with pytest.raises(ValueError):
        load_target_host("pilot0", hosts_dir=tmp_path)


def test_atomic_write_pointer_preserves_previous_and_is_idempotent(tmp_path: Path) -> None:
    current = tmp_path / "current-release.json"
    previous = tmp_path / "previous-release.json"
    rel1 = _sample_manifest("pilot0-20261224-r1", ADMIN_HEX_1, OP_HEX_1)
    rel2 = _sample_manifest("pilot0-20261225-r1", ADMIN_HEX_2, OP_HEX_2)

    assert write_release_manifest(rel1, current_path=current, previous_path=previous) is True
    assert load_release_manifest(current) == rel1
    assert not previous.exists()
    assert stat.S_IMODE(current.stat().st_mode) == 0o644

    # Re-writing the exact same release is a no-op and does not clobber previous.
    assert write_release_manifest(rel1, current_path=current, previous_path=previous) is False
    assert not previous.exists()

    # Upgrading rotates rel1 into previous-release.json atomically.
    assert write_release_manifest(rel2, current_path=current, previous_path=previous) is True
    assert load_release_manifest(current) == rel2
    assert load_release_manifest(previous) == rel1


def test_resolve_admin_release_precedence_and_fail_closed(tmp_path: Path, caplog) -> None:
    current = tmp_path / "current-release.json"
    previous = tmp_path / "previous-release.json"

    # Neither file nor env -> fail closed (never falls back to a hardcoded stale digest).
    with pytest.raises(ReleaseManifestError, match="No active Admin release found"):
        resolve_admin_release(current_path=current, env={})

    # Transitional env fallback works only when current-release.json does not exist.
    caplog.clear()
    resolved_env = resolve_admin_release(
        current_path=current,
        env={"EPM_ADMIN_IMAGE_SHA": ADMIN_HEX_1, "EPM_ADMIN_RELEASE_REF": "rel:pilot0-env"},
    )
    assert resolved_env.digest_hex == ADMIN_HEX_1
    assert resolved_env.image_id == f"sha256:{ADMIN_HEX_1}"
    assert resolved_env.release_ref == "rel:pilot0-env"
    assert resolved_env.source == "env:EPM_ADMIN_IMAGE_SHA"
    assert "legacy_env_release_pin_used" in caplog.text

    # Once current-release.json exists, it takes precedence over env.
    rel2 = _sample_manifest("pilot0-20261225-r1", ADMIN_HEX_2, OP_HEX_2)
    write_release_manifest(rel2, current_path=current, previous_path=previous)
    resolved_file = resolve_admin_release(
        current_path=current,
        env={"EPM_ADMIN_IMAGE_SHA": ADMIN_HEX_1},
    )
    assert resolved_file.digest_hex == ADMIN_HEX_2
    assert resolved_file.release_ref == "rel:pilot0-20261225-r1"
    assert resolved_file.source == str(current)

    # Corrupt current-release.json MUST fail closed rather than silently falling back to env.
    current.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(ReleaseManifestError, match="Invalid release manifest"):
        resolve_admin_release(
            current_path=current,
            env={"EPM_ADMIN_IMAGE_SHA": ADMIN_HEX_1},
        )


def test_rejects_symlinked_release_pointer(tmp_path: Path) -> None:
    real = tmp_path / "real.json"
    link = tmp_path / "current-release.json"
    link.symlink_to(real)

    with pytest.raises(ReleaseManifestError, match="Symlink"):
        write_release_manifest(
            _sample_manifest(), current_path=link, previous_path=tmp_path / "prev.json"
        )

    with pytest.raises(ReleaseManifestError, match="Symlink"):
        resolve_admin_release(current_path=link, env={"EPM_ADMIN_IMAGE_SHA": ADMIN_HEX_1})


def test_collect_protected_release_digests_unions_all_sources(tmp_path: Path) -> None:
    current = tmp_path / "current-release.json"
    previous = tmp_path / "previous-release.json"
    unit = tmp_path / "epm-h03-identity.service"
    legacy = tmp_path / "run_identity.py"

    write_release_manifest(
        _sample_manifest("pilot0-20261224-r1", ADMIN_HEX_1, OP_HEX_1),
        current_path=current,
        previous_path=previous,
    )
    write_release_manifest(
        _sample_manifest("pilot0-20261225-r1", ADMIN_HEX_2, OP_HEX_2),
        current_path=current,
        previous_path=previous,
    )
    env_hex = "e" * 64
    legacy_hex = "f" * 64
    unit.write_text(f'Environment="EPM_ADMIN_IMAGE_SHA={env_hex}"\n', encoding="utf-8")
    legacy.write_text(f'MANIFEST = "{legacy_hex}"\n', encoding="utf-8")

    digests = collect_protected_release_digests(
        current_path=current,
        previous_path=previous,
        identity_unit_paths=(unit,),
        legacy_run_identity_path=legacy,
    )
    assert digests == {
        f"sha256:{ADMIN_HEX_1}",
        f"sha256:{ADMIN_HEX_2}",
        f"sha256:{OP_HEX_1}",
        f"sha256:{OP_HEX_2}",
        f"sha256:{env_hex}",
        f"sha256:{legacy_hex}",
    }


def test_cli_write_pointer_and_show_target(tmp_path: Path, capsys) -> None:
    current = tmp_path / "current-release.json"
    previous = tmp_path / "previous-release.json"

    rc = main(
        [
            "write-pointer",
            "--release-tag",
            "pilot0-20261225-r1",
            "--admin-digest",
            ADMIN_HEX_1,
            "--operator-digest",
            OP_HEX_1,
            "--current-path",
            str(current),
            "--previous-path",
            str(previous),
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["changed"] is True
    assert load_release_manifest(current).admin_image.digest == f"sha256:{ADMIN_HEX_1}"

    rc = main(["show-target", "--target", "pilot0", "--format", "json"])
    assert rc == 0
    target_out = json.loads(capsys.readouterr().out)
    assert target_out["gcp"]["vm"] == "epm-h02-host"


def test_normalize_sha256_digest_rejects_short_or_invalid() -> None:
    assert normalize_sha256_digest(ADMIN_HEX_1) == f"sha256:{ADMIN_HEX_1}"
    assert normalize_sha256_digest(f"SHA256:{ADMIN_HEX_1.upper()}") == f"sha256:{ADMIN_HEX_1}"
    with pytest.raises(ReleaseManifestError):
        normalize_sha256_digest("not-a-digest")


def test_wizards_load_host_specs_and_preserve_h0312_identity_sync() -> None:
    app_root = Path(__file__).resolve().parents[6]
    redeploy = (app_root / "scripts" / "epm-hosted-redeploy.sh").read_text(encoding="utf-8")
    add_op = (app_root / "scripts" / "epm-hosted-add-operator.sh").read_text(encoding="utf-8")
    run_id = (app_root / "deploy" / "hosted-mvp" / "gcp" / "run_identity.py").read_text(
        encoding="utf-8"
    )

    assert "deploy/hosts/${TARGET}.json" in redeploy
    assert "/etc/epm/current-release.json" in redeploy
    assert "/srv/epm/data/host/backup-proxy/inventory.sqlite" in redeploy
    assert "/srv/epm/data/host/h07-onboarding/inventory.sqlite" in redeploy

    assert "deploy/hosts/${TARGET}.json" in add_op
    assert "/opt/epm/h0312/run_identity.py" in add_op

    assert "fbd748d8c3ffbbb230337f27672b8479bb841ce2dc8ff4f5772144816c9ea7f8" not in run_id
    assert "rel-pilot0-h0610" not in run_id
    assert "resolve_admin_release" in run_id
    assert not (app_root / "scripts" / "epm-pilot0-add-operator.sh").exists()
