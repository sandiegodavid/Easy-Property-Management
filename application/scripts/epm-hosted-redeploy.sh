#!/usr/bin/env bash
# epm-hosted-redeploy.sh -- zero-operator redeploy wizard for candidate / Pilot 0.
#
# Builds a new release, preserves admin_principals, wipes operators + R2
# recovery bucket, redeploys Admin on the new image, cleans obsolete
# releases. End state: zero operators, seed dataset ready to provision.
#
# Run interactively on macOS from the repository root:
#   bash application/scripts/epm-hosted-redeploy.sh --target candidate
#   bash application/scripts/epm-hosted-redeploy.sh --target pilot0
#
# Destructive stages require typed confirmation. Nothing is deleted in
# inspect mode. See docs/hosting/operations/hosted-redeploy.md.
set -euo pipefail
umask 077

TARGET=""
ACTION="wizard"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --target) TARGET="${2:-}"; shift 2 ;;
    inspect|wizard) ACTION="$1"; shift ;;
    -h|--help)
      sed -n '2,16p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
      exit 0 ;;
    *) echo "Unknown argument: $1 (use --help)" >&2; exit 2 ;;
  esac
done
[[ "$TARGET" == "candidate" || "$TARGET" == "pilot0" ]] || {
  echo "ERROR: --target candidate|pilot0 is required." >&2; exit 2; }
[[ "$(uname -s)" == "Darwin" ]] || { echo "Run from macOS." >&2; exit 2; }
[[ -t 0 && -t 1 ]] || { echo "Run interactively in a terminal." >&2; exit 2; }

# --- Target constants (loaded from application/deploy/hosts/<target>.json) --
REPO="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
HOST_SPEC="$REPO/application/deploy/hosts/${TARGET}.json"
[[ -f "$HOST_SPEC" && ! -L "$HOST_SPEC" ]] || {
  echo "ERROR: Missing or symlinked host spec: $HOST_SPEC" >&2; exit 2; }
if [[ -x "$REPO/application/.venv/bin/python" ]]; then
  eval "$(PYTHONPATH="$REPO/application/apps/server" \
    "$REPO/application/.venv/bin/python" -B \
    -m app.modules.host_agent.infrastructure.release_manifest \
    show-target --target "$TARGET" --hosts-dir "$REPO/application/deploy/hosts")"
  PROJECT="$EPM_HOST_PROJECT"
  ZONE="$EPM_HOST_ZONE"
  VM="$EPM_HOST_VM"
  INSTANCE_ID="$EPM_HOST_INSTANCE_ID"
  DISK_UUID="$EPM_HOST_DISK_UUID"
  DOMAIN="$EPM_HOST_DOMAIN"
  IMAGE_PREFIX="$EPM_HOST_IMAGE_PREFIX"
  R2_BUCKET="$EPM_HOST_R2_RECOVERY_BUCKET"
  SPEC_R2_ENDPOINT="$EPM_HOST_R2_ENDPOINT"
  ONBOARDING_CONFIG="$EPM_HOST_ONBOARDING_CONFIG"
  ADMIN_DB="$EPM_HOST_ADMIN_DB"
else
  eval "$(python3 - "$HOST_SPEC" "$TARGET" <<'PYEOF'
import json, shlex, sys
from pathlib import Path
spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
if spec.get("target") != sys.argv[2]:
    raise SystemExit(f"Target mismatch in {sys.argv[1]}")
pairs = {
    "PROJECT": spec["gcp"]["project"],
    "ZONE": spec["gcp"]["zone"],
    "VM": spec["gcp"]["vm"],
    "INSTANCE_ID": spec["gcp"]["instance_id"],
    "DISK_UUID": spec["host"]["data_disk_uuid"],
    "DOMAIN": spec["host"]["domain"],
    "IMAGE_PREFIX": spec["host"]["image_prefix"],
    "R2_BUCKET": spec["storage"]["r2_recovery_bucket"],
    "SPEC_R2_ENDPOINT": spec["storage"]["r2_endpoint"],
    "ONBOARDING_CONFIG": spec["host"]["onboarding_config"],
    "ADMIN_DB": spec["host"]["admin_db"],
}
for k, v in pairs.items():
    print(f"{k}={shlex.quote(str(v))}")
PYEOF
  )"
fi
if [[ "$TARGET" == "candidate" ]]; then
  DEFAULT_TAG="h07-$(date -u +%Y%m%d)-r1"
else
  DEFAULT_TAG="pilot0-$(date -u +%Y%m%d)-r1"
fi
R2_ENDPOINT="${R2_ENDPOINT:-$SPEC_R2_ENDPOINT}"
STATE_DIR="$HOME/Library/Application Support/EPM/hosted-redeploy/$TARGET"
mkdir -p "$STATE_DIR"

say()  { printf '\n== %s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
die()  { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
confirm() {
  local reply; printf '%s [y/N] ' "$1"; read -r reply
  [[ "$reply" =~ ^[yY]([eE][sS])?$ ]]
}
typed_confirm() { # typed_confirm <expected> <prompt>
  local reply; printf '%s\nType exactly: %s\n> ' "$2" "$1"; read -r reply
  [[ "$reply" == "$1" ]] || die "Confirmation mismatch; aborted, nothing deleted in this stage."
}
ssh_host() {
  gcloud compute ssh "$VM" --project="$PROJECT" --zone="$ZONE" \
    --tunnel-through-iap --command="$1"
}

verify_host() {
  say "Verifying $VM identity (instance ID + /srv/epm/data UUID)"
  local got_id
  got_id="$(gcloud compute instances describe "$VM" --project="$PROJECT" \
    --zone="$ZONE" --format='value(id)')"
  [[ "$got_id" == "$INSTANCE_ID" ]] || die \
    "Instance ID mismatch: got $got_id, expected $INSTANCE_ID. Stop."
  ssh_host "sudo EXPECTED_DISK_UUID='$DISK_UUID' bash -lc '
    uuid=\$(findmnt -no UUID /srv/epm/data)
    [[ \"\$uuid\" == \"\$EXPECTED_DISK_UUID\" ]] || {
      echo \"ERROR: disk UUID mismatch: got \$uuid\" >&2; exit 1; }
    echo \"Host identity verified: $VM / \$uuid\"'"
}

inspect_state() {
  say "Current state on $VM (read-only)"
  ssh_host "sudo ADMIN_DB='$ADMIN_DB' bash -lc '
    docker ps --format \"{{.Names}} {{.Image}} {{.Status}}\" || true
    python3 - <<PYEOF
import os, sqlite3
db = sqlite3.connect(\"file:\" + os.environ[\"ADMIN_DB\"] + \"?mode=ro\", uri=True)
for table in (\"operators\", \"admin_principals\", \"qualified_releases\"):
    try:
        n = db.execute(f\"SELECT count(*) FROM {table}\").fetchone()[0]
        print(f\"{table}: {n} rows\")
    except sqlite3.Error as e:
        print(f\"{table}: unavailable ({e})\")
PYEOF
    df -B1 / /srv/epm/data | tail -n +2'"
}

build_release() {
  say "Stage 1/6: build release"
  local tag
  printf 'Release tag [%s]: ' "$DEFAULT_TAG"; read -r tag
  tag="${tag:-$DEFAULT_TAG}"
  [[ "$tag" =~ ^[a-z0-9][a-z0-9-]*$ ]] || die "Invalid tag: $tag"
  RELEASE_TAG="$tag"
  confirm "Package and build $IMAGE_PREFIX-operator:$tag and $IMAGE_PREFIX-admin:$tag on $VM?" \
    || die "Build declined."
  mkdir -p /private/tmp/epm-agent-bundle
  if [[ -f /private/tmp/epm-agent-bundle/dependencies.lock \
     && -d /private/tmp/epm-agent-bundle/wheelhouse ]]; then
    say "Reusing cached lockfile + wheelhouse in /private/tmp/epm-agent-bundle"
  else
    # Candidate may not stage /opt/epm/agent-bundle; Pilot 0 does.
    local bundle_vm="$VM"
    [[ "$TARGET" == "candidate" ]] && bundle_vm="epm-h02-host"
    say "Fetching lockfile + wheelhouse from $bundle_vm"
    gcloud compute ssh "$bundle_vm" --project="$PROJECT" --zone="$ZONE" \
      --tunnel-through-iap \
      --command='sudo tar -C /opt/epm/agent-bundle -cf - dependencies.lock wheelhouse' \
      | tar -C /private/tmp/epm-agent-bundle -xf -
  fi
  ( cd "$REPO/application"
    npm run build && npm run build:admin && npm run build:central )
  local build_dir archive remote_archive sha
  build_dir="$(mktemp -d /private/tmp/epm-build.XXXXXX)"
  ( cd "$REPO/application"
    PYTHONPATH="apps/server:." .venv/bin/python scripts/hosted_package.py \
      --component operator --architecture amd64 \
      --lock /private/tmp/epm-agent-bundle/dependencies.lock \
      --wheelhouse /private/tmp/epm-agent-bundle/wheelhouse \
      --output "$build_dir/operator"
    PYTHONPATH="apps/server:." .venv/bin/python scripts/hosted_package.py \
      --component admin --identity --architecture amd64 \
      --lock /private/tmp/epm-agent-bundle/dependencies.lock \
      --wheelhouse /private/tmp/epm-agent-bundle/wheelhouse \
      --output "$build_dir/admin" )
  archive="$build_dir/contexts.tar.gz"
  remote_archive="/tmp/${build_dir##*/}.tar.gz"
  COPYFILE_DISABLE=1 tar --no-xattrs --exclude='._*' \
    -C "$build_dir" -czf "$archive" operator admin
  sha="$(shasum -a 256 "$archive" | cut -d ' ' -f 1)"
  gcloud compute scp "$archive" "$VM:$remote_archive" \
    --project="$PROJECT" --zone="$ZONE" --tunnel-through-iap
  ssh_host "
    set -e
    printf '%s  %s\n' '$sha' '$remote_archive' | sha256sum -c -
    BUILD_DIR=\$(mktemp -d /tmp/epm-build.XXXXXX)
    tar -C \"\$BUILD_DIR\" -xzf '$remote_archive'
    sudo docker buildx build --platform linux/amd64 --network=none \
      --provenance=false --load -t $IMAGE_PREFIX-operator:$RELEASE_TAG \
      \"\$BUILD_DIR/operator\"
    sudo docker buildx build --platform linux/amd64 --network=none \
      --provenance=false --load -t $IMAGE_PREFIX-admin:$RELEASE_TAG \
      \"\$BUILD_DIR/admin\"
    sudo docker image inspect --format '{{.RepoTags}} {{.Id}}' \
      $IMAGE_PREFIX-operator:$RELEASE_TAG $IMAGE_PREFIX-admin:$RELEASE_TAG"
  say "Record the image IDs above. Build complete; no host state changed."
}

preserve_principals() {
  say "Stage 2/6: preserve admin_principals"
  PRINCIPALS_FILE="$STATE_DIR/admin_principals-$(date -u +%Y%m%dT%H%M%SZ).sql"
  ssh_host "sudo python3 - <<'PYEOF'
import sqlite3
db = sqlite3.connect('file:$ADMIN_DB?mode=ro', uri=True)
for line in db.iterdump():
    if 'admin_principals' in line:
        print(line)
PYEOF" > "$PRINCIPALS_FILE"
  chmod 600 "$PRINCIPALS_FILE"
  PRINCIPALS_ROWS="$(grep -c 'INSERT INTO' "$PRINCIPALS_FILE" || true)"
  say "Exported $PRINCIPALS_ROWS admin_principals rows to $PRINCIPALS_FILE"
  [[ "$PRINCIPALS_ROWS" -gt 0 ]] || die \
    "Zero admin_principals exported. Refusing to wipe without preserved principals."
}

wipe_host() {
  # CORRECTED 2026-12-24: deleting operator rows from admin.sqlite breaks
  # identity qualification. Supported zero-operator path is a fresh seed:
  # initialize_store + copied control_meta/admin_principals, installed
  # 65532:65532 mode 600. Seed in a temp dir as uid 65532 (container uid
  # maps to host root, so in-container seed fails ownership checks; the
  # STORE parent chain is root-700, so host seed must use a temp dir).
  say "Stage 3/6: wipe operators on $VM (fresh admin seed)"
  verify_host
  inspect_state
  typed_confirm "DELETE $TARGET OPERATORS" \
    "This stops identity, moves admin.sqlite aside, seeds a fresh zero-operator admin DB (control_meta + admin_principals copied), and deletes operator data trees on $VM ($DOMAIN). Other target untouched."
  ssh_host "sudo ADMIN_DB='$ADMIN_DB' bash -lc '
    set -e
    systemctl restart epm-ingress-projection.service
    systemctl stop epm-tunnel.service || true
    systemctl stop epm-h03-identity.service || true
    systemctl stop epm-h07-capacity.service epm-h07-controller.service epm-h07-worker.service epm-h07-test-sender.service || true
    systemctl stop epm-backup-proxy.service || true
    for unit in \$(systemctl list-units --plain --no-legend \"epm-pilot0-operator@*.service\" \"epm-operator@*.service\" 2>/dev/null | awk \"{print \\\$1}\"); do
      systemctl stop \"\$unit\" || true
    done
    docker ps -aq --filter \"name=epm-op-\" | xargs -r docker rm -f
    STAMP=\$(date -u +%Y%m%dT%H%M%SZ)
    mv \"\$ADMIN_DB\" \"\$ADMIN_DB.pre-wipe-\$STAMP\"
    echo \"Moved aside: \$ADMIN_DB.pre-wipe-\$STAMP\"
    rm -rf /tmp/epm-seed && mkdir -m 700 /tmp/epm-seed && chown 65532:65532 /tmp/epm-seed
    setpriv --reuid=65532 --regid=65532 --clear-groups /opt/epm/host-agent-onboarding/bin/python -B -c \"
from pathlib import Path
from app.platform.config import application_root
from app.platform.hosted_schema import initialize_store
from app.platform.schema_resources import HostedStore
initialize_store(HostedStore.ADMIN, Path(\\\"/tmp/epm-seed/admin.sqlite\\\"), application_directory=application_root())
print(\\\"seeded\\\")
\"
    python3 - \"\$ADMIN_DB.pre-wipe-\$STAMP\" <<PYEOF
import sqlite3, sys
new = sqlite3.connect(\"/tmp/epm-seed/admin.sqlite\")
old = sqlite3.connect(f\"file:{sys.argv[1]}?mode=ro\", uri=True)
for t in (\"control_meta\", \"admin_principals\", \"qualified_releases\", \"workspace_policies\", \"storage_policies\"):
    if not old.execute(\"SELECT 1 FROM sqlite_master WHERE type=char(116,97,98,108,101) AND name=?\", (t,)).fetchone(): print(t, \"absent, skipped\"); continue
    if not new.execute(\"SELECT 1 FROM sqlite_master WHERE type=char(116,97,98,108,101) AND name=?\", (t,)).fetchone(): print(t, \"absent, skipped\"); continue
    rows = old.execute(f\"SELECT * FROM {t}\").fetchall()
    if not rows: print(t, \"0 rows\"); continue
    ph = \",\".join(\"?\"*len(rows[0]))
    new.executemany(f\"INSERT INTO {t} VALUES ({ph})\", rows)
    print(t, len(rows), \"copied\")
new.commit()
assert new.execute(\"SELECT count(*) FROM operators\").fetchone()[0] == 0
new.close(); old.close()
PYEOF
    install -o 65532 -g 65532 -m 600 /tmp/epm-seed/admin.sqlite \"\$ADMIN_DB\"
    echo \"Fresh zero-operator admin.sqlite installed.\"
    shopt -s nullglob
    trees=(/srv/epm/data/workspace/*/)
    if (( \${#trees[@]} )); then rm -rf -- \"\${trees[@]}\"; fi
    remaining=(/srv/epm/data/workspace/*/)
    (( \${#remaining[@]} == 0 )) || { echo \"ERROR: operator data trees remain\" >&2; exit 1; }
    echo \"Operator data trees verified empty.\"
    # Stale operator state outside admin.sqlite breaks re-add of same
    # slug (2026-12-24 Pilot 0 demo-a): registry duplicate, inventory
    # principals, docker networks, control/scratch trees.
    for base in /srv/epm/data/control /srv/epm/data/scratch; do
      trees=(\$base/*/)
      if (( \${#trees[@]} )); then rm -rf -- \"\${trees[@]}\"; fi
    done
    docker network ls --format \"{{.Name}}\" | grep \"^epm-op-\" | xargs -r docker network rm || true
    for reg in /etc/epm/pilot0-operators/registry.json /etc/epm/candidate-operators/registry.json; do
      if [ -f \"\$reg\" ]; then
        cp -a \"\$reg\" \"\$reg.pre-redeploy-\$STAMP\"
        python3 -c \"import json,sys; p=sys.argv[1]; d=json.load(open(p)); d[\\\"operators\\\"]={}; json.dump(d,open(p,\\\"w\\\"),indent=2)\" \"\$reg\"
        echo \"Registry cleared: \$reg\"
      fi
    done
    if [ -f /srv/epm/data/host/h07-test-inbox/invitations.json ]; then
      cp -a /srv/epm/data/host/h07-test-inbox/invitations.json \"/srv/epm/data/host/h07-test-inbox/invitations.json.pre-redeploy-\$STAMP\"
      printf '[]\n' > /srv/epm/data/host/h07-test-inbox/invitations.json
      echo \"Test inbox cleared: /srv/epm/data/host/h07-test-inbox/invitations.json\"
    fi
    for inv_db in \
      /srv/epm/data/host/inventory/inventory.sqlite \
      /srv/epm/data/host/backup-proxy/inventory.sqlite \
      /srv/epm/data/host/h07-onboarding/inventory.sqlite; do
      if [ -f \"\$inv_db\" ]; then
        /opt/epm/host-agent-onboarding/bin/python -B - \"\$inv_db\" \"\$STAMP\" <<PYINV
import os, shutil, sqlite3, stat, sys, tempfile
from pathlib import Path
from app.platform.config import application_root
from app.platform.hosted_schema import initialize_store
from app.platform.schema_resources import HostedStore
dst_path = Path(sys.argv[1])
stamp = sys.argv[2]
old_stat = dst_path.stat()
candidates = (
    application_root(),
    Path(\"/opt/epm/h07-onboarding/schema-lib\"),
    Path(\"/opt/epm/host-agent/lib\"),
)
schema_root = next(
    (c for c in candidates if (c / \"database\" / \"host-inventory-migrations\").is_dir()),
    None,
)
if schema_root is None:
    raise SystemExit(f\"host-inventory-migrations not found under {candidates}\")
seed_dir = Path(tempfile.mkdtemp(prefix=f\".{dst_path.name}.seed.\", dir=dst_path.parent))
os.chmod(seed_dir, 0o700)
try:
    tmp_path = seed_dir / dst_path.name
    initialize_store(HostedStore.HOST_INVENTORY, tmp_path, application_directory=schema_root)
    old = sqlite3.connect(f\"file:{dst_path}?mode=ro\", uri=True)
    new = sqlite3.connect(str(tmp_path))
    try:
        if old.execute(\"SELECT 1 FROM sqlite_master WHERE type=char(116,97,98,108,101) AND name=char(104,111,115,116,95,105,100,101,110,116,105,116,121)\").fetchone():
            rows = old.execute(\"SELECT * FROM host_identity\").fetchall()
            if rows:
                ph = \",\".join(\"?\" * len(rows[0]))
                new.executemany(f\"INSERT INTO host_identity VALUES ({ph})\", rows)
                new.commit()
        assert new.execute(\"SELECT count(*) FROM operator_principals\").fetchone()[0] == 0
    finally:
        new.close()
        old.close()
    os.chown(tmp_path, old_stat.st_uid, old_stat.st_gid)
    os.chmod(tmp_path, stat.S_IMODE(old_stat.st_mode))
    backup_base = Path(f\"{dst_path}.pre-redeploy-{stamp}\")
    os.replace(dst_path, backup_base)
    for suffix in (\"-wal\", \"-shm\"):
        sidecar = Path(f\"{dst_path}{suffix}\")
        if sidecar.exists():
            os.replace(sidecar, Path(f\"{backup_base}{suffix}\"))
    os.replace(tmp_path, dst_path)
    print(\"HOST_INVENTORY reinitialized cleanly:\", dst_path)
finally:
    shutil.rmtree(seed_dir, ignore_errors=True)
PYINV
      fi
    done
    systemctl start epm-backup-proxy.service
    systemctl is-active epm-backup-proxy.service
    getent group epm-export-spool >/dev/null || groupadd --system epm-export-spool
    install -d -o root -g epm-export-spool -m 1770 /srv/epm/export-spool
    echo \"Stale operator state cleared.\"'"
}

wipe_r2() {
  say "Stage 4/6: empty R2 recovery bucket"
  if [[ -z "$R2_BUCKET" ]]; then
    warn "R2 bucket for $TARGET not configured. Set EPM_R2_BUCKET and re-run this stage manually."
    return 0
  fi
  typed_confirm "EMPTY $R2_BUCKET" \
    "This deletes every object in R2 bucket $R2_BUCKET (bucket and credentials are kept)."
  if command -v aws >/dev/null && [[ -n "${R2_ENDPOINT:-}" ]]; then
    local profile="r2-$TARGET"
    aws s3 rm "s3://$R2_BUCKET" --recursive --endpoint-url "$R2_ENDPOINT" \
      --profile "$profile"
    local remaining
    remaining="$(aws s3 ls "s3://$R2_BUCKET" --recursive \
      --endpoint-url "$R2_ENDPOINT" --profile "$profile" | wc -l | tr -d ' ')"
    [[ "$remaining" == "0" ]] || die "R2 bucket not empty: $remaining objects remain."
    say "R2 bucket $R2_BUCKET verified empty."
  else
    warn "aws CLI / R2_ENDPOINT not available; empty $R2_BUCKET manually and verify object count is 0 before redeploy."
    confirm "Have you emptied $R2_BUCKET and verified 0 objects?" \
      || die "R2 wipe not confirmed; stopping before redeploy."
  fi
}

sync_venv() {
  # Seed schema comes from host venv; sync app + database from new
  # admin image BEFORE wipe/seed or identity probe fails on skew.
  say "Stage 2b/6: sync host onboarding venv from admin image"
  ssh_host "
    set -e
    # Host onboarding venv must match new images or protect step fails
    # (e.g. unit_counter TypeError). Sync app package from admin image.
    CID=\$(sudo docker create $IMAGE_PREFIX-admin:$RELEASE_TAG)
    sudo docker cp \$CID:/opt/epm/venv/lib/python3.14/site-packages/app /tmp/app-new
    sudo docker rm \$CID
    SP=/opt/epm/host-agent-onboarding/lib/python3.14/site-packages
    sudo rm -rf \$SP/app.bak-redeploy
    sudo mv \$SP/app \$SP/app.bak-redeploy
    sudo mv /tmp/app-new \$SP/app
    # Merge BOTH image database subsets into venv lib/database and
    # schema-lib/database: admin image has admin migrations, operator
    # image has workspace sqlite-migrations. Either alone breaks seed
    # (2026-12-24 Pilot 0: runtime workspace_id None).
    for img in admin operator; do
      CID=\$(sudo docker create $IMAGE_PREFIX-\$img:$RELEASE_TAG)
      sudo rm -rf /tmp/lib-\$img && sudo docker cp \$CID:/opt/epm/venv/lib /tmp/lib-\$img
      sudo docker rm \$CID
      sudo cp -a /tmp/lib-\$img/database/. /opt/epm/host-agent-onboarding/lib/database/
      sudo cp -a /tmp/lib-\$img/database/. /opt/epm/h07-onboarding/schema-lib/database/
      if [ -f /tmp/lib-\$img/alembic.ini ]; then
        sudo cp /tmp/lib-\$img/alembic.ini /opt/epm/host-agent-onboarding/lib/alembic.ini
        sudo cp /tmp/lib-\$img/alembic.ini /opt/epm/h07-onboarding/schema-lib/alembic.ini
      fi
    done
    echo venv-synced"
}


qualify_release() {
  # Fresh seed loses capacity profile/snapshot and qualification bundle;
  # Admin then lists no compatible release and Sample portfolio locks.
  # Qualify the new operator image, point onboarding config at it, and
  # run candidate_onboarding bootstrap while identity is stopped.
  say "Stage 4b/6: qualify operator release + onboarding bootstrap"
  ssh_host "
    set -e
    sudo test -f $ONBOARDING_CONFIG || { echo 'No onboarding config; skipping bootstrap.'; exit 0; }
    sudo systemctl stop epm-h07-capacity.service epm-h07-controller.service epm-h07-worker.service || true
    DIGEST=\$(sudo docker image inspect --format '{{.Id}}' $IMAGE_PREFIX-operator:$RELEASE_TAG | sed 's/^sha256://')
    sudo DIGEST=\$DIGEST TARGET='$TARGET' RELEASE_TAG='$RELEASE_TAG' IMAGE_PREFIX='$IMAGE_PREFIX' python3 - <<'PYEOF'
import sqlite3, uuid, time, json, os
db=sqlite3.connect('/srv/epm/data/host/h0312-identity/admin.sqlite')
cols=[r[1] for r in db.execute('PRAGMA table_info(qualified_releases)')]
prev=db.execute('SELECT * FROM qualified_releases ORDER BY qualified_at DESC LIMIT 1').fetchone()
assert prev, 'no prior qualified release to copy schema fields from'
row=dict(zip(cols,prev)); rid=str(uuid.uuid4())
row.update(release_id=rid,artifact_digest=os.environ['DIGEST'],
  artifact_ref=os.environ['IMAGE_PREFIX']+'-operator:'+os.environ['RELEASE_TAG'],
  qualification_ref=os.environ.get('TARGET','candidate')+':'+os.environ['RELEASE_TAG'],
  qualified_at=int(time.time()*1000),revision=1)
db.execute('INSERT INTO qualified_releases ('+','.join(cols)+') VALUES ('+','.join('?'*len(cols))+')',[row[c] for c in cols])
if db.execute('SELECT COUNT(*) FROM workspace_policies').fetchone()[0]==0:
    now=int(time.time()*1000)
    for code,units,members,test in [('pilot',None,1,0),('trial',100,5,1),('starter',10,5,1),('growth',25,5,1),('professional',50,5,1),('business',100,10,1)]:
        db.execute('INSERT INTO workspace_policies VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',(str(uuid.uuid4()),code,1,units,members,'unmetered_fair_use',None,86400,7,1,test,now))
    print('seeded workspace_policies')
db.commit(); db.close()
cfg=json.load(open('$ONBOARDING_CONFIG'))
cfg['release_id']=rid; cfg['release_digest']=os.environ['DIGEST']
json.dump(cfg,open('$ONBOARDING_CONFIG','w'),indent=2)
print('qualified operator release',rid)
PYEOF
    sudo chmod 600 $ONBOARDING_CONFIG
    sudo /opt/epm/host-agent-onboarding/bin/python -B /opt/epm/h07-onboarding/candidate_onboarding.py --config $ONBOARDING_CONFIG bootstrap

    # Stale control recovery points reference emptied R2 and break
    # verify-recovery (backup proxy EOF). Reset state, keep meta.
    sudo cp -a /srv/epm/data/host/admin-recovery/admin-recovery.sqlite /srv/epm/data/host/admin-recovery/admin-recovery.sqlite.pre-redeploy 2>/dev/null || true
    sudo python3 - <<'PYEOF2'
import sqlite3
r=sqlite3.connect('/srv/epm/data/host/admin-recovery/admin-recovery.sqlite')
r.execute("UPDATE control_backup_state SET last_point_id=NULL,protected_admin_snapshot_ref=NULL,protected_inventory_manifest_ref=NULL,protected_config_revision=NULL,protected_source_generation=NULL,protection_state='unknown',dirty_since=NULL,consecutive_failures=0,last_error_code=NULL,revision=revision+1 WHERE id=1")
r.commit()
print('control recovery state reset')
PYEOF2
    sudo systemctl start epm-h07-capacity.service epm-h07-controller.service epm-h07-worker.service epm-h07-test-sender.service"
}


redeploy_admin() {
  say "Stage 5/6: redeploy Admin on $IMAGE_PREFIX-admin:$RELEASE_TAG"
  confirm "Roll Admin MANIFEST to the new image and restart identity service?" \
    || die "Redeploy declined."
  ssh_host "
    set -e
    NEW_ID=\$(sudo docker image inspect --format '{{.Id}}' \
      $IMAGE_PREFIX-admin:$RELEASE_TAG | sed 's/^sha256://')
    OP_ID=\$(sudo docker image inspect --format '{{.Id}}' \
      $IMAGE_PREFIX-operator:$RELEASE_TAG | sed 's/^sha256://')
    printf '%s\n' \"\$NEW_ID\" | grep -Eq '^[0-9a-f]{64}\$'
    printf '%s\n' \"\$OP_ID\" | grep -Eq '^[0-9a-f]{64}\$'
    sudo NEW_ID=\"\$NEW_ID\" OP_ID=\"\$OP_ID\" RELEASE_TAG='$RELEASE_TAG' IMAGE_PREFIX='$IMAGE_PREFIX' python3 - <<'PYEOF'
import datetime, json, os, stat, tempfile
from pathlib import Path
def assert_not_symlinked(p: Path) -> None:
    cur = p
    while True:
        if cur.is_symlink():
            raise SystemExit(f'Symlink path is not allowed: {cur}')
        if cur.parent == cur:
            break
        cur = cur.parent
def read_nofollow(p: Path) -> dict:
    assert_not_symlinked(p)
    fd = os.open(p, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    with os.fdopen(fd, 'r', encoding='utf-8') as h:
        if not stat.S_ISREG(os.fstat(h.fileno()).st_mode):
            raise SystemExit(f'Not a regular file: {p}')
        data = json.loads(h.read())
    if not isinstance(data, dict):
        raise SystemExit(f'Invalid release manifest JSON object: {p}')
    return data
def atomic_write(p: Path, payload: dict) -> None:
    assert_not_symlinked(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    assert_not_symlinked(p)
    encoded = (json.dumps(payload, indent=2, sort_keys=True) + '\n').encode('utf-8')
    fd, tmp_name = tempfile.mkstemp(prefix=f'.{p.name}.tmp.', dir=p.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, 'wb') as h:
            os.fchmod(h.fileno(), 0o644)
            h.write(encoded)
            h.flush()
            os.fsync(h.fileno())
        os.replace(tmp_path, p)
        dfd = os.open(p.parent, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) | getattr(os, 'O_NOFOLLOW', 0))
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
def pin_identity(d: dict) -> dict:
    return {k: v for k, v in d.items() if k != 'created_at'}
current = Path('/etc/epm/current-release.json')
previous = Path('/etc/epm/previous-release.json')
assert_not_symlinked(current)
assert_not_symlinked(previous)
tag = os.environ['RELEASE_TAG']
prefix = os.environ['IMAGE_PREFIX']
payload = {
    'schema_version': 1,
    'release_tag': tag,
    'release_ref': f'rel:{tag}',
    'created_at': datetime.datetime.now(datetime.UTC).strftime('%Y-%m-%dT%H:%M:%SZ'),
    'schema_compat': 'greenfield-v1',
    'admin_image': {'ref': f'{prefix}-admin:{tag}', 'digest': 'sha256:' + os.environ['NEW_ID']},
    'operator_image': {'ref': f'{prefix}-operator:{tag}', 'digest': 'sha256:' + os.environ['OP_ID']},
}
if current.exists():
    prior = read_nofollow(current)
    if pin_identity(prior) == pin_identity(payload):
        print('Unchanged /etc/epm/current-release.json ->', tag)
    else:
        atomic_write(previous, prior)
        atomic_write(current, payload)
        print('Rotated previous-release.json & wrote /etc/epm/current-release.json ->', tag)
else:
    atomic_write(current, payload)
    print('Wrote /etc/epm/current-release.json ->', tag)
PYEOF
    UNIT=\$(sudo systemctl show -p FragmentPath --value epm-h03-identity.service)
    if ! sudo grep -q 'EPM_ADMIN_IMAGE_SHA=' \"\$UNIT\"; then
      # Env may live in a drop-in; systemctl cat lists every file.
      for f in \$(sudo systemctl cat epm-h03-identity.service | grep -oE '^# /[^ ]+' | cut -c3-); do
        if sudo grep -q 'EPM_ADMIN_IMAGE_SHA=' \"\$f\"; then UNIT=\"\$f\"; break; fi
      done
    fi
    if sudo grep -q 'EPM_ADMIN_IMAGE_SHA=' \"\$UNIT\"; then
      sudo cp -p \"\$UNIT\" \"\$UNIT.bak-\$(date -u +%Y%m%dT%H%M%SZ)\"
      sudo sed -i -E \"s/EPM_ADMIN_IMAGE_SHA=[0-9a-f]{64}/EPM_ADMIN_IMAGE_SHA=\$NEW_ID/\" \"\$UNIT\"
      sudo grep -n 'EPM_ADMIN_IMAGE_SHA=' \"\$UNIT\"
    fi
    sudo systemctl restart epm-ingress-projection.service
    sudo systemctl stop epm-tunnel.service || true
    sudo systemctl stop epm-h03-identity.service || true
    sudo systemctl daemon-reload
    sudo systemctl start epm-h03-identity.service
    sleep 50
    sudo systemctl is-active epm-h03-identity.service
    sudo docker ps --format '{{.Names}} {{.Image}} {{.Status}}'
    sudo systemctl restart epm-tunnel.service
    sleep 5
    curl -s -o /dev/null -w 'admin %{http_code}\n' https://admin.$DOMAIN/"
  say "Verify Admin sign-in at https://admin.$DOMAIN/ and zero operators listed."
  confirm "Admin sign-in works and zero operators are listed?" \
    || die "Post-redeploy verification not confirmed. Rollback: restore /etc/epm/previous-release.json (and unit backup if present) and restart epm-h03-identity.service."
}

cleanup_releases() {
  say "Stage 6/6: clean obsolete releases"
  ssh_host "sudo docker images --format '{{.Repository}}:{{.Tag}} {{.ID}} {{.Size}}' \
    | grep -E '^$IMAGE_PREFIX-' || true"
  warn "Keeping $RELEASE_TAG and the previous release as rollback until smoke passes."
  confirm "Remove other $IMAGE_PREFIX images listed above (typed confirmation follows)?" \
    || { say "Cleanup skipped."; return 0; }
  typed_confirm "DELETE OLD $TARGET RELEASES" \
    "Removes $IMAGE_PREFIX images except $RELEASE_TAG and the newest other tag."
  ssh_host "sudo KEEP_TAG='$RELEASE_TAG' PREFIX='$IMAGE_PREFIX' bash -lc '
    tags=\$(docker images --format \"{{.Repository}}:{{.Tag}}\" | grep \"^\$PREFIX-\" | sort -u)
    previous=\$(echo \"\$tags\" | grep -v \":\$KEEP_TAG\$\" | tail -1 || true)
    echo \"Keeping: \$KEEP_TAG and rollback \$previous\"
    for ref in \$tags; do
      case \"\$ref\" in
        *\":\$KEEP_TAG\"|\"\$previous\") ;;
        *) docker rmi \"\$ref\" || true ;;
      esac
    done'"
}

main() {
  say "Target: $TARGET ($VM, $DOMAIN)"
  verify_host
  inspect_state
  if [[ "$ACTION" == "inspect" ]]; then
    say "Inspect only; nothing changed."
    return 0
  fi
  build_release
  preserve_principals
  sync_venv
  wipe_host
  wipe_r2
  qualify_release
  redeploy_admin
  cleanup_releases
  say "Done. End state: zero operators on $TARGET, admin_principals preserved ($PRINCIPALS_ROWS rows), release $RELEASE_TAG deployed."
  say "Next: smoke gate (throwaway operator or Admin-only), then record tag + image IDs in the H07 checkpoint."
}

main
