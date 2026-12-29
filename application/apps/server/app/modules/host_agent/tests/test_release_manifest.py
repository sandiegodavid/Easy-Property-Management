"""Focused tests for declarative host inventory and atomic release pointers (epm-ctl PR 1)."""

from __future__ import annotations

import importlib.util
import json
import stat
import subprocess
import sys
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
    created_at: str = "2026-12-25T16:30:00Z",
) -> ReleaseManifest:
    return ReleaseManifest(
        release_tag=tag,
        release_ref=f"rel:{tag}",
        created_at=created_at,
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


def test_target_host_rejects_extra_secret_traversal_and_mismatch(tmp_path: Path) -> None:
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

    with_traversal = json.loads(json.dumps(base))
    with_traversal["host"]["admin_db"] = "/srv/epm/../etc/shadow"
    (tmp_path / "pilot0.json").write_text(json.dumps(with_traversal), encoding="utf-8")
    with pytest.raises(ValueError, match="Parent traversal"):
        load_target_host("pilot0", hosts_dir=tmp_path)


def test_release_manifest_rejects_bad_release_ref() -> None:
    with pytest.raises(ValueError):
        ReleaseManifest(
            release_tag="pilot0-20261225-r1",
            release_ref=":leading-punct",
            created_at="2026-12-25T16:30:00Z",
            admin_image=ImagePin(ref="img:1", digest=f"sha256:{ADMIN_HEX_1}"),
        )
    with pytest.raises(ValueError):
        ReleaseManifest(
            release_tag="pilot0-20261225-r1",
            release_ref="r" * 129,
            created_at="2026-12-25T16:30:00Z",
            admin_image=ImagePin(ref="img:1", digest=f"sha256:{ADMIN_HEX_1}"),
        )


def test_atomic_write_pointer_preserves_previous_across_timestamp_retries(tmp_path: Path) -> None:
    current = tmp_path / "current-release.json"
    previous = tmp_path / "previous-release.json"
    rel1 = _sample_manifest("pilot0-20261224-r1", ADMIN_HEX_1, OP_HEX_1, "2026-12-24T10:00:00Z")
    rel2_t1 = _sample_manifest("pilot0-20261225-r1", ADMIN_HEX_2, OP_HEX_2, "2026-12-25T10:00:00Z")
    rel2_t2 = _sample_manifest("pilot0-20261225-r1", ADMIN_HEX_2, OP_HEX_2, "2026-12-25T10:05:00Z")

    assert write_release_manifest(rel1, current_path=current, previous_path=previous) is True
    assert load_release_manifest(current) == rel1
    assert not previous.exists()
    assert stat.S_IMODE(current.stat().st_mode) == 0o644

    # Upgrade rotates rel1 -> previous.
    assert write_release_manifest(rel2_t1, current_path=current, previous_path=previous) is True
    assert load_release_manifest(current) == rel2_t1
    assert load_release_manifest(previous) == rel1

    # Retrying the exact same pins with a later created_at is a no-op and preserves rel1 in previous.
    assert write_release_manifest(rel2_t2, current_path=current, previous_path=previous) is False
    assert load_release_manifest(current) == rel2_t1
    assert load_release_manifest(previous) == rel1


def test_resolve_admin_release_precedence_and_fail_closed(tmp_path: Path, caplog) -> None:
    current = tmp_path / "current-release.json"
    previous = tmp_path / "previous-release.json"

    with pytest.raises(ReleaseManifestError, match="No active Admin release found"):
        resolve_admin_release(current_path=current, env={})

    with pytest.raises(ReleaseManifestError, match="Invalid EPM_ADMIN_RELEASE_REF"):
        resolve_admin_release(
            current_path=current,
            env={"EPM_ADMIN_IMAGE_SHA": ADMIN_HEX_1, "EPM_ADMIN_RELEASE_REF": ":bad-ref"},
        )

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

    rel2 = _sample_manifest("pilot0-20261225-r1", ADMIN_HEX_2, OP_HEX_2)
    write_release_manifest(rel2, current_path=current, previous_path=previous)
    resolved_file = resolve_admin_release(
        current_path=current,
        env={"EPM_ADMIN_IMAGE_SHA": ADMIN_HEX_1},
    )
    assert resolved_file.digest_hex == ADMIN_HEX_2
    assert resolved_file.release_ref == "rel:pilot0-20261225-r1"
    assert resolved_file.source == str(current)

    current.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(ReleaseManifestError, match="Invalid release manifest"):
        resolve_admin_release(
            current_path=current,
            env={"EPM_ADMIN_IMAGE_SHA": ADMIN_HEX_1},
        )


def test_rejects_file_parent_ancestor_and_dangling_symlinks(tmp_path: Path) -> None:
    # Direct file symlink
    real = tmp_path / "real.json"
    link = tmp_path / "current-release.json"
    link.symlink_to(real)
    with pytest.raises(ReleaseManifestError, match="Symlink"):
        write_release_manifest(
            _sample_manifest(), current_path=link, previous_path=tmp_path / "prev.json"
        )
    with pytest.raises(ReleaseManifestError, match="Symlink"):
        resolve_admin_release(current_path=link, env={"EPM_ADMIN_IMAGE_SHA": ADMIN_HEX_1})
    with pytest.raises(ReleaseManifestError, match="Symlink"):
        collect_protected_release_digests(
            current_path=link,
            previous_path=tmp_path / "prev.json",
            identity_unit_paths=(),
            identity_dropin_dir=None,
            legacy_run_identity_path=tmp_path / "none.py",
        )

    # Dangling parent symlink (parent.exists() is False, parent.is_symlink() is True)
    dangling_parent = tmp_path / "dangling-dir"
    dangling_parent.symlink_to(tmp_path / "nonexistent-target")
    dangling_child = dangling_parent / "current-release.json"
    with pytest.raises(ReleaseManifestError, match="Symlink"):
        write_release_manifest(
            _sample_manifest(), current_path=dangling_child, previous_path=tmp_path / "prev2.json"
        )
    with pytest.raises(ReleaseManifestError, match="Symlink"):
        resolve_admin_release(current_path=dangling_child, env={"EPM_ADMIN_IMAGE_SHA": ADMIN_HEX_1})

    # Intermediate ancestor symlink
    real_dir = tmp_path / "real-dir"
    real_dir.mkdir()
    ancestor_link = tmp_path / "ancestor-link"
    ancestor_link.symlink_to(real_dir)
    nested_path = ancestor_link / "sub" / "current-release.json"
    with pytest.raises(ReleaseManifestError, match="Symlink"):
        write_release_manifest(
            _sample_manifest(), current_path=nested_path, previous_path=tmp_path / "prev3.json"
        )
    with pytest.raises(ReleaseManifestError, match="Symlink"):
        load_target_host("pilot0", hosts_dir=ancestor_link / "hosts")


def test_collect_protected_release_digests_unions_dropins_and_ignores_comments(
    tmp_path: Path,
) -> None:
    current = tmp_path / "current-release.json"
    previous = tmp_path / "previous-release.json"
    unit = tmp_path / "epm-h03-identity.service"
    dropin_dir = tmp_path / "epm-h03-identity.service.d"
    dropin_dir.mkdir()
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
    dropin_hex = "1" * 64
    commented_hex = "9" * 64
    legacy_hex = "f" * 64
    unit.write_text(
        f'# Environment="EPM_ADMIN_IMAGE_SHA={commented_hex}"\n'
        f'Environment="EPM_ADMIN_IMAGE_SHA={env_hex.upper()}"\n',
        encoding="utf-8",
    )
    (dropin_dir / "99-pin.conf").write_text(
        f'Environment="EPM_ADMIN_IMAGE_SHA=sha256:{dropin_hex}"\n', encoding="utf-8"
    )
    legacy.write_text(f'MANIFEST = "{legacy_hex}"\n', encoding="utf-8")

    digests = collect_protected_release_digests(
        current_path=current,
        previous_path=previous,
        identity_unit_paths=(unit,),
        identity_dropin_dir=dropin_dir,
        legacy_run_identity_path=legacy,
    )
    assert digests == {
        f"sha256:{ADMIN_HEX_1}",
        f"sha256:{ADMIN_HEX_2}",
        f"sha256:{OP_HEX_1}",
        f"sha256:{OP_HEX_2}",
        f"sha256:{env_hex}",
        f"sha256:{dropin_hex}",
        f"sha256:{legacy_hex}",
    }


def test_cli_write_pointer_seed_from_live_and_aliases(tmp_path: Path, capsys, monkeypatch) -> None:
    current = tmp_path / "current-release.json"
    previous = tmp_path / "previous-release.json"

    # Initial write
    assert (
        main(
            [
                "write-pointer",
                "--release-tag",
                "pilot0-20261224-r1",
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
        == 0
    )
    assert json.loads(capsys.readouterr().out)["changed"] is True

    # Upgrade to r2 via seed-from-live (mock docker inspect)
    def fake_check_output(cmd, **kwargs):
        ref = cmd[-1]
        if "admin" in ref:
            return f"sha256:{ADMIN_HEX_2}\n"
        return f"sha256:{OP_HEX_2}\n"

    monkeypatch.setattr(subprocess, "check_output", fake_check_output)
    assert (
        main(
            [
                "seed-from-live",
                "--release-tag",
                "pilot0-20261225-r1",
                "--admin-image",
                "epm-pilot0-admin:pilot0-20261225-r1",
                "--operator-image",
                "epm-pilot0-operator:pilot0-20261225-r1",
                "--current-path",
                str(current),
                "--previous-path",
                str(previous),
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["changed"] is True
    assert load_release_manifest(previous).release_tag == "pilot0-20261224-r1"

    # Repeat seed-from-live for same release -> no-op, previous stays r1!
    assert (
        main(
            [
                "seed-from-live",
                "--release-tag",
                "pilot0-20261225-r1",
                "--admin-image",
                "epm-pilot0-admin:pilot0-20261225-r1",
                "--operator-image",
                "epm-pilot0-operator:pilot0-20261225-r1",
                "--current-path",
                str(current),
                "--previous-path",
                str(previous),
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["changed"] is False
    assert load_release_manifest(previous).release_tag == "pilot0-20261224-r1"

    # Both show-target and print-target-env alias work
    assert main(["show-target", "--target", "pilot0", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["gcp"]["vm"] == "epm-h02-host"
    assert main(["print-target-env", "--target", "pilot0"]) == 0
    assert "EPM_HOST_VM=epm-h02-host" in capsys.readouterr().out


def test_run_identity_active_admin_release_primary_and_stdlib_fallback(
    tmp_path: Path, monkeypatch
) -> None:
    app_root = Path(__file__).resolve().parents[6]
    run_id_path = app_root / "deploy" / "hosted-mvp" / "gcp" / "run_identity.py"

    # 1. Primary path (release_manifest importable)
    spec = importlib.util.spec_from_file_location("test_run_identity_primary", run_id_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    current = tmp_path / "current-release.json"
    write_release_manifest(
        _sample_manifest("pilot0-20261225-r1", ADMIN_HEX_2, OP_HEX_2),
        current_path=current,
        previous_path=tmp_path / "previous-release.json",
    )
    monkeypatch.setattr(mod, "CURRENT_RELEASE_PATH", current)
    resolved = mod._active_admin_release()
    assert resolved.digest_hex == ADMIN_HEX_2
    assert resolved.release_ref == "rel:pilot0-20261225-r1"

    # 2. Stdlib fallback path (when release_manifest is absent from older identity venv)
    monkeypatch.setitem(sys.modules, "app.modules.host_agent.infrastructure.release_manifest", None)
    spec_fb = importlib.util.spec_from_file_location("test_run_identity_fallback", run_id_path)
    assert spec_fb and spec_fb.loader
    mod_fb = importlib.util.module_from_spec(spec_fb)
    spec_fb.loader.exec_module(mod_fb)

    monkeypatch.setattr(mod_fb, "CURRENT_RELEASE_PATH", current)
    resolved_fb = mod_fb._active_admin_release()
    assert resolved_fb.digest_hex == ADMIN_HEX_2
    assert resolved_fb.release_ref == "rel:pilot0-20261225-r1"

    # Missing file + unset env fails closed in fallback too
    monkeypatch.setattr(mod_fb, "CURRENT_RELEASE_PATH", tmp_path / "missing.json")
    monkeypatch.delenv("EPM_ADMIN_IMAGE_SHA", raising=False)
    with pytest.raises(RuntimeError, match="No active Admin release found"):
        mod_fb._active_admin_release()


def test_normalize_sha256_digest_rejects_short_or_invalid() -> None:
    assert normalize_sha256_digest(ADMIN_HEX_1) == f"sha256:{ADMIN_HEX_1}"
    assert normalize_sha256_digest(f"SHA256:{ADMIN_HEX_1.upper()}") == f"sha256:{ADMIN_HEX_1}"
    with pytest.raises(ReleaseManifestError):
        normalize_sha256_digest("not-a-digest")


def test_wizards_host_specs_traversal_guard_and_redeploy_inventory_reset() -> None:
    app_root = Path(__file__).resolve().parents[6]
    redeploy = (app_root / "scripts" / "epm-hosted-redeploy.sh").read_text(encoding="utf-8")
    add_op_path = app_root / "scripts" / "epm-hosted-add-operator.sh"
    add_op = add_op_path.read_text(encoding="utf-8")
    run_id = (app_root / "deploy" / "hosted-mvp" / "gcp" / "run_identity.py").read_text(
        encoding="utf-8"
    )

    assert "deploy/hosts/${TARGET}.json" in redeploy
    assert "HostedStore.HOST_INVENTORY" in redeploy
    assert "DELETE FROM operator_principals" not in redeploy
    assert "epm-backup-proxy.service" in redeploy

    assert "deploy/hosts/${TARGET}.json" in add_op
    assert "/opt/epm/h0312/run_identity.py" in add_op
    assert "chown root:root /opt/epm/h07-onboarding/run_identity.py" in add_op
    assert "chmod 0644 /opt/epm/h07-onboarding/run_identity.py" in add_op
    assert "rm -f /opt/epm/h07-onboarding/run_identity.py" not in add_op

    # Path traversal via --target must be rejected immediately
    bad_target = subprocess.run(
        ["bash", str(add_op_path), "--target", "../../etc/passwd"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_target.returncode == 2
    assert "invalid target identifier" in bad_target.stderr

    assert "fbd748d8c3ffbbb230337f27672b8479bb841ce2dc8ff4f5772144816c9ea7f8" not in run_id
    assert "rel-pilot0-h0610" not in run_id
    assert "resolve_admin_release" in run_id
    assert not (app_root / "scripts" / "epm-pilot0-add-operator.sh").exists()


def test_redeploy_pyinv_resets_populated_host_inventory_in_0750_dir(tmp_path: Path) -> None:
    import sqlite3

    from app.platform.hosted_schema import initialize_store
    from app.platform.schema_resources import HostedStore

    app_root = Path(__file__).resolve().parents[6]
    redeploy = (app_root / "scripts" / "epm-hosted-redeploy.sh").read_text(encoding="utf-8")
    pyinv = redeploy.split("<<PYINV\n", 1)[1].split("\nPYINV", 1)[0].replace('\\"', '"')

    # Seed a populated HOST_INVENTORY in a 0700 staging dir, then move it into a 0750 dir
    # (mirroring /srv/epm/data/host/backup-proxy owned root:epm-backup-proxy mode 0750).
    seed_dir = tmp_path / "seed"
    seed_dir.mkdir(mode=0o700)
    src_db = seed_dir / "inventory.sqlite"
    initialize_store(HostedStore.HOST_INVENTORY, src_db, application_directory=app_root)
    conn = sqlite3.connect(src_db)
    conn.execute(
        "INSERT INTO host_identity (id, host_id, deployment_id, filesystem_identity, "
        "agent_contract_version, created_at) VALUES (1, ?, ?, 'uuid-1', 'v1', 1000)",
        ("11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"),
    )
    conn.execute(
        "INSERT INTO operator_principals (operator_id, workspace_id, host_uid, host_gid, "
        "assigned_at, retired_at, cleanup_verified_at, revision) "
        "VALUES (?, ?, 100001, 100001, 1000, NULL, NULL, 1)",
        ("33333333-3333-4333-8333-333333333333", "44444444-4444-4444-8444-444444444444"),
    )
    conn.commit()
    conn.close()

    proxy_dir = tmp_path / "backup-proxy"
    proxy_dir.mkdir(mode=0o750)
    proxy_dir.chmod(0o750)
    live_db = proxy_dir / "inventory.sqlite"
    src_db.replace(live_db)
    live_db.chmod(0o640)
    (proxy_dir / "inventory.sqlite-wal").write_bytes(b"wal")
    (proxy_dir / "inventory.sqlite-shm").write_bytes(b"shm")

    proc = subprocess.run(
        [sys.executable, "-B", "-c", pyinv, str(live_db), "20261225T180000Z"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "HOST_INVENTORY reinitialized cleanly" in proc.stdout
    assert stat.S_IMODE(live_db.stat().st_mode) == 0o640
    assert (proxy_dir / "inventory.sqlite.pre-redeploy-20261225T180000Z").is_file()
    assert (proxy_dir / "inventory.sqlite.pre-redeploy-20261225T180000Z-wal").is_file()
    assert (proxy_dir / "inventory.sqlite.pre-redeploy-20261225T180000Z-shm").is_file()
    assert not any(p.name.startswith(".inventory.sqlite.seed.") for p in proxy_dir.iterdir())

    verify = sqlite3.connect(live_db)
    try:
        assert verify.execute("SELECT count(*) FROM operator_principals").fetchone()[0] == 0
        host_rows = verify.execute(
            "SELECT host_id, filesystem_identity FROM host_identity"
        ).fetchall()
        assert host_rows == [("11111111-1111-4111-8111-111111111111", "uuid-1")]
    finally:
        verify.close()
