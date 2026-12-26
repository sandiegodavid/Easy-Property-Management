#!/usr/bin/env bash
#
# Interactive wizard for Admin "Add operator" on a hosted GCP VM (epm-h07-candidate
# or Pilot 0 epm-h02-host) without live transactional email.
#
# Usage:
#   bash application/scripts/epm-hosted-add-operator.sh [--target candidate|pilot0] [--sync-services]
#
# Everything above the "STAGES" marker is the wizard library: do not hand-edit
# it. Author the per-step stages below the marker.

set -euo pipefail

# ──────────────────────────────────────────────────────────────────────────
# Wizard library: delightful, consistent UX, identical across every wizard.
# ──────────────────────────────────────────────────────────────────────────

if [[ -t 1 ]] && command -v tput >/dev/null 2>&1 && [[ "$(tput colors 2>/dev/null || echo 0)" -ge 8 ]]; then
  BOLD=$(tput bold); DIM=$(tput dim); RESET=$(tput sgr0)
  BLUE=$(tput setaf 4); GREEN=$(tput setaf 2); YELLOW=$(tput setaf 3); RED=$(tput setaf 1)
else
  BOLD=""; DIM=""; RESET=""; BLUE=""; GREEN=""; YELLOW=""; RED=""
fi

TOTAL_STAGES=0
_STAGE_INDEX=0
ENV_FILE="${ENV_FILE:-.env}"
WRITTEN_ENV=()
WRITTEN_SECRET=()
SKIPPED=()

_clear() {
  [[ -t 1 ]] || return 0
  if command -v tput >/dev/null 2>&1; then tput clear; else printf '\033[2J\033[3J\033[H'; fi
}

banner() {
  _clear
  printf '\n%s%s  %s%s\n' "$BOLD" "$BLUE" "$1" "$RESET"
  printf '%s  %s stages%s\n\n' "$DIM" "$TOTAL_STAGES" "$RESET"
  printf '%s  You drive the browser; this wizard tells you exactly what to do and\n' "$DIM"
  printf '  captures the values you copy back. Stop any time with Ctrl-C and re-run\n'
  printf '  later, since it remembers values already saved.%s\n' "$RESET"
  pause "Ready to start?"
}

stage() {
  _clear
  _STAGE_INDEX=$((_STAGE_INDEX + 1))
  printf '\n%s%s▸ Stage %s/%s · %s%s\n' \
    "$BOLD" "$BLUE" "$_STAGE_INDEX" "$TOTAL_STAGES" "$1" "$RESET"
}

say()  { printf '  %s\n' "$1"; }
step() { printf '  %s•%s %s\n' "$BLUE" "$RESET" "$1"; }
note() { printf '  %s%s%s\n' "$DIM" "$1" "$RESET"; }
warn() { printf '  %s⚠ %s%s\n' "$YELLOW" "$1" "$RESET"; }

open_url() {
  local url="$1"
  printf '  %s↗ opening%s %s\n' "$GREEN" "$RESET" "$url"
  { if   command -v wslview     >/dev/null 2>&1; then wslview "$url"
    elif command -v explorer.exe >/dev/null 2>&1; then explorer.exe "$url"
    elif command -v xdg-open    >/dev/null 2>&1; then xdg-open "$url"
    elif command -v open        >/dev/null 2>&1; then open "$url"
    else warn "couldn't open a browser; visit it manually: $url"; fi
  } >/dev/null 2>&1 || warn "couldn't open a browser, so visit it manually: $url"
}

pause() {
  printf '  %s%s%s ' "$DIM" "${1:-Press Enter to continue}" "$RESET"
  read -r _ || true
}

confirm() {
  local reply=""
  printf '  %s? %s [y/N] ' "$YELLOW" "$1"
  read -r reply || true
  [[ "$reply" =~ ^[Yy] ]]
}

_existing() {
  [[ -f "$ENV_FILE" ]] || return 1
  local line; line=$(grep -E "^${1}=" "$ENV_FILE" | tail -n1) || return 1
  printf '%s' "${line#*=}"
}

ask() {
  local key="$1" prompt="$2" current input
  current=$(_existing "$key" || true)
  if [[ -n "$current" ]]; then
    printf '  %s%s%s %s[Enter keeps current]%s ' "$BOLD" "$prompt" "$RESET" "$DIM" "$RESET"
  else
    printf '  %s%s%s ' "$BOLD" "$prompt" "$RESET"
  fi
  read -r input || true
  [[ -z "$input" && -n "$current" ]] && input="$current"
  printf -v "$key" '%s' "$input"
}

finish() {
  _clear
  printf '\n%s%s  ✓ Setup complete%s\n' "$BOLD" "$GREEN" "$RESET"
  (( ${#WRITTEN_ENV[@]} ))    && note "wrote ${#WRITTEN_ENV[@]} value(s) to $ENV_FILE: ${WRITTEN_ENV[*]}"
  (( ${#WRITTEN_SECRET[@]} )) && note "set ${#WRITTEN_SECRET[@]} GitHub secret(s): ${WRITTEN_SECRET[*]}"
  if (( ${#SKIPPED[@]} )); then
    printf '\n'; warn "still to do by hand:"
    for s in "${SKIPPED[@]}"; do note "  - $s"; done
  fi
  printf '\n'
}

# ──────────────────────────────────────────────────────────────────────────
# STAGES: Hosted Admin Add Operator (without live transactional email)
# ──────────────────────────────────────────────────────────────────────────

TOTAL_STAGES=5

usage() {
  cat <<'EOF'
Usage: epm-hosted-add-operator.sh [options]

Options:
  --target candidate|pilot0   Target GCP host profile (default: candidate)
  --sync-services             Deploy/update onboarding scripts & systemd units
                              (default: enabled on candidate, disabled on pilot0)
  -h, --help                  Show this help and exit

Environment overrides:
  EPM_TARGET, TARGET_PROJECT, TARGET_ZONE, TARGET_VM, TARGET_INSTANCE_ID,
  TARGET_DISK_UUID, TARGET_DOMAIN, TARGET_PROFILE_REF, AUDIENCE_URL,
  AUTH_DIR, ONBOARDING_CONFIG, INBOX_FILE
EOF
}

TARGET="${EPM_TARGET:-candidate}"
SYNC_SERVICES=""

while (( $# > 0 )); do
  case "$1" in
    --target)
      [[ $# -ge 2 ]] || { echo "Missing value for --target" >&2; exit 2; }
      TARGET="$2"
      shift 2
      ;;
    --sync-services)
      SYNC_SERVICES="true"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
ONBOARDING_PY="$APP_DIR/deploy/hosted-mvp/gcp/candidate_onboarding.py"
if [[ ! "$TARGET" =~ ^[a-z0-9][a-z0-9-]*$ ]]; then
  echo "Unsupported --target '$TARGET' (invalid target identifier)." >&2
  exit 2
fi
HOST_SPEC="$APP_DIR/deploy/hosts/${TARGET}.json"
if [[ ! -f "$HOST_SPEC" || -L "$HOST_SPEC" ]]; then
  echo "Unsupported --target '$TARGET' (missing or symlinked host inventory $HOST_SPEC)." >&2
  exit 2
fi
if [[ -x "$APP_DIR/.venv/bin/python" ]]; then
  eval "$(PYTHONPATH="$APP_DIR/apps/server" \
    "$APP_DIR/.venv/bin/python" -B \
    -m app.modules.host_agent.infrastructure.release_manifest \
    show-target --target "$TARGET" --hosts-dir "$APP_DIR/deploy/hosts")"
  SPEC_LABEL="$EPM_HOST_LABEL"
  SPEC_PROJECT="$EPM_HOST_PROJECT"
  SPEC_ZONE="$EPM_HOST_ZONE"
  SPEC_VM="$EPM_HOST_VM"
  SPEC_INSTANCE_ID="$EPM_HOST_INSTANCE_ID"
  SPEC_DISK_UUID="$EPM_HOST_DISK_UUID"
  SPEC_DOMAIN="$EPM_HOST_DOMAIN"
  SPEC_PROFILE_REF="$EPM_HOST_PROFILE_REF"
  SPEC_AUDIENCE_URL="$EPM_HOST_AUDIENCE_URL"
  SPEC_AUTH_DIR="$EPM_HOST_AUTH_DIR"
  SPEC_ONBOARDING_CONFIG="$EPM_HOST_ONBOARDING_CONFIG"
  SPEC_INBOX_FILE="$EPM_HOST_INBOX_FILE"
  SPEC_HOST_INVENTORY_DB="$EPM_HOST_INVENTORY_DB"
  SPEC_REQUIRE_ADMIN_BACKUP="$EPM_HOST_REQUIRE_ADMIN_BACKUP"
  SPEC_OFFER_OPEN_CLAIM="$EPM_HOST_OFFER_OPEN_CLAIM"
  SPEC_DEFAULT_SYNC_SERVICES="$EPM_HOST_DEFAULT_SYNC_SERVICES"
else
  eval "$(python3 - "$HOST_SPEC" "$TARGET" <<'PY'
import json, shlex, sys
from pathlib import Path
spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
if spec.get("target") != sys.argv[2]:
    raise SystemExit(f"Target mismatch in {sys.argv[1]}")
pairs = {
    "SPEC_LABEL": spec["label"],
    "SPEC_PROJECT": spec["gcp"]["project"],
    "SPEC_ZONE": spec["gcp"]["zone"],
    "SPEC_VM": spec["gcp"]["vm"],
    "SPEC_INSTANCE_ID": spec["gcp"]["instance_id"],
    "SPEC_DISK_UUID": spec["host"]["data_disk_uuid"],
    "SPEC_DOMAIN": spec["host"]["domain"],
    "SPEC_PROFILE_REF": spec["host"]["profile_ref"],
    "SPEC_AUDIENCE_URL": f"https://console.cloud.google.com/auth/audience?project={spec['gcp']['oauth_audience_project']}",
    "SPEC_AUTH_DIR": spec["host"]["auth_dir"],
    "SPEC_ONBOARDING_CONFIG": spec["host"]["onboarding_config"],
    "SPEC_INBOX_FILE": spec["host"]["local_claim_inbox"],
    "SPEC_HOST_INVENTORY_DB": spec["host"]["host_inventory_db"],
    "SPEC_REQUIRE_ADMIN_BACKUP": str(spec["rollout"]["require_admin_backup_before_restart"]).lower(),
    "SPEC_OFFER_OPEN_CLAIM": str(spec["rollout"]["offer_open_claim_in_browser"]).lower(),
    "SPEC_DEFAULT_SYNC_SERVICES": str(spec["rollout"]["default_sync_services"]).lower(),
}
for k, v in pairs.items():
    print(f"{k}={shlex.quote(str(v))}")
PY
  )"
fi
TARGET_LABEL="$SPEC_LABEL"
if [[ "$TARGET" == "candidate" ]]; then
  TARGET_PROJECT="${TARGET_PROJECT:-${CANDIDATE_PROJECT:-$SPEC_PROJECT}}"
  TARGET_ZONE="${TARGET_ZONE:-${CANDIDATE_ZONE:-$SPEC_ZONE}}"
  TARGET_VM="${TARGET_VM:-${CANDIDATE_VM:-$SPEC_VM}}"
  TARGET_DOMAIN="${TARGET_DOMAIN:-${CANDIDATE_DOMAIN:-$SPEC_DOMAIN}}"
else
  TARGET_PROJECT="${TARGET_PROJECT:-$SPEC_PROJECT}"
  TARGET_ZONE="${TARGET_ZONE:-$SPEC_ZONE}"
  TARGET_VM="${TARGET_VM:-$SPEC_VM}"
  TARGET_DOMAIN="${TARGET_DOMAIN:-$SPEC_DOMAIN}"
fi
TARGET_INSTANCE_ID="${TARGET_INSTANCE_ID:-$SPEC_INSTANCE_ID}"
TARGET_DISK_UUID="${TARGET_DISK_UUID:-$SPEC_DISK_UUID}"
TARGET_PROFILE_REF="${TARGET_PROFILE_REF:-$SPEC_PROFILE_REF}"
AUDIENCE_URL="${AUDIENCE_URL:-$SPEC_AUDIENCE_URL}"
AUTH_DIR="${AUTH_DIR:-$SPEC_AUTH_DIR}"
ONBOARDING_CONFIG="${ONBOARDING_CONFIG:-$SPEC_ONBOARDING_CONFIG}"
INBOX_FILE="${INBOX_FILE:-$SPEC_INBOX_FILE}"
HOST_INVENTORY_DB="${HOST_INVENTORY_DB:-$SPEC_HOST_INVENTORY_DB}"
REQUIRE_ADMIN_BACKUP="$SPEC_REQUIRE_ADMIN_BACKUP"
OFFER_OPEN_CLAIM="$SPEC_OFFER_OPEN_CLAIM"
: "${SYNC_SERVICES:=$SPEC_DEFAULT_SYNC_SERVICES}"

_ssh_host() {
  gcloud compute ssh "$TARGET_VM" \
    --project="$TARGET_PROJECT" \
    --zone="$TARGET_ZONE" \
    --tunnel-through-iap \
    --command="$1"
}

banner "EPM Hosted Add Operator Wizard · ${TARGET_LABEL} (${TARGET_VM} · ${TARGET_DOMAIN})"

# ── Stage 1: Verify target host identity, collect details & OAuth audience ──
stage "Target verification, operator details & Google OAuth audience"
say "Target: ${TARGET_LABEL} · ${TARGET_VM} (${TARGET_DOMAIN})"
say "Live transactional email stays disabled; this wizard retrieves the one-time"
say "claim URL from ${INBOX_FILE}."
say ""
if ! command -v gcloud >/dev/null 2>&1; then
  warn "gcloud CLI is required on PATH."
  exit 1
fi
if [[ ! -f "$ONBOARDING_PY" ]]; then
  warn "Missing $ONBOARDING_PY"
  exit 1
fi

say "Verifying target VM instance ID and /srv/epm/data UUID over IAP SSH..."
_ssh_host "sudo EXPECTED_VM_ID='${TARGET_INSTANCE_ID}' EXPECTED_DISK_UUID='${TARGET_DISK_UUID}' bash -lc '
set -eu
vm_id=\$(curl -fsS -H \"Metadata-Flavor: Google\" http://metadata.google.internal/computeMetadata/v1/instance/id)
disk_uuid=\$(findmnt -no UUID /srv/epm/data)
if [[ \"\$vm_id\" != \"\$EXPECTED_VM_ID\" ]]; then
  echo \"ERROR: VM instance ID mismatch: got \$vm_id, expected \$EXPECTED_VM_ID\" >&2
  exit 1
fi
if [[ \"\$disk_uuid\" != \"\$EXPECTED_DISK_UUID\" ]]; then
  echo \"ERROR: /srv/epm/data UUID mismatch: got \$disk_uuid, expected \$EXPECTED_DISK_UUID\" >&2
  exit 1
fi
echo \"Verified host ID=\$vm_id disk_uuid=\$disk_uuid\"
'"

ask OPERATOR_EMAIL "Invited Google email (e.g. operator@example.com):"
ask OPERATOR_SLUG "Workspace slug (lowercase, e.g. maple-pm):"
if [[ -z "$OPERATOR_EMAIL" || -z "$OPERATOR_SLUG" ]]; then
  warn "Both email and workspace slug are required."
  exit 1
fi
if [[ ! "$OPERATOR_SLUG" =~ ^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$ ]] || [[ "$OPERATOR_SLUG" == "admin" || "$OPERATOR_SLUG" == "login" ]]; then
  warn "Invalid workspace slug: $OPERATOR_SLUG"
  exit 1
fi
note "Target workspace URL: https://${OPERATOR_SLUG}.${TARGET_DOMAIN}"
say ""
if ! confirm "Is ${OPERATOR_EMAIL} already added to Google OAuth test users?"; then
  open_url "$AUDIENCE_URL"
  step "Under Test users, click '+ Add users', add ${OPERATOR_EMAIL}, and Save."
  pause "Press Enter once ${OPERATOR_EMAIL} is saved in Google Cloud Console"
fi

# ── Stage 2: Verify or sync H07 onboarding services on target VM ──────────
stage "Onboarding services check on ${TARGET_VM}"
if [[ "$SYNC_SERVICES" == "true" ]]; then
  say "Syncing checked-in onboarding scripts and systemd units on ${TARGET_VM}."
  if confirm "Deploy/update candidate_onboarding.py and restart onboarding services on ${TARGET_VM}?"; then
    COPYFILE_DISABLE=1 tar -C "$(dirname "$ONBOARDING_PY")" -cf - \
      "$(basename "$ONBOARDING_PY")" candidate_protection.py run_identity.py launch_operator.py operator_backup_runner.py \
      -C "$APP_DIR" alembic.ini demo/dataset.json demo/seed.py \
      | _ssh_host "sudo AUTH_DIR='${AUTH_DIR}' ONBOARDING_CONFIG='${ONBOARDING_CONFIG}' INBOX_FILE='${INBOX_FILE}' HOST_INVENTORY_DB='${HOST_INVENTORY_DB}' TARGET_DOMAIN='${TARGET_DOMAIN}' TARGET_DISK_UUID='${TARGET_DISK_UUID}' TARGET_PROFILE_REF='${TARGET_PROFILE_REF}' bash -lc '
set -eu
mkdir -p /opt/epm/h07-onboarding /opt/epm/h07-onboarding/schema-lib/demo /opt/epm/pilot0 /opt/epm/h0312
tar -xf - -C /opt/epm/h07-onboarding
if [ -f /opt/epm/h07-onboarding/run_identity.py ]; then
  install -o root -g root -m 0644 /opt/epm/h07-onboarding/run_identity.py /opt/epm/h0312/run_identity.py
  chown root:root /opt/epm/h07-onboarding/run_identity.py
  chmod 0644 /opt/epm/h07-onboarding/run_identity.py
fi
for f in launch_operator.py operator_backup_runner.py; do
  if [ -f \"/opt/epm/h07-onboarding/\$f\" ]; then
    mv -f \"/opt/epm/h07-onboarding/\$f\" \"/opt/epm/pilot0/\$f\"
    chown root:root \"/opt/epm/pilot0/\$f\"
  fi
done
chmod 0644 /opt/epm/pilot0/launch_operator.py 2>/dev/null || true
chmod 0755 /opt/epm/pilot0/operator_backup_runner.py 2>/dev/null || true
if [ -f /opt/epm/h07-onboarding/alembic.ini ]; then
  mv -f /opt/epm/h07-onboarding/alembic.ini /opt/epm/h07-onboarding/schema-lib/alembic.ini
  if [ -d /opt/epm/host-agent-onboarding/lib ]; then
    cp -f /opt/epm/h07-onboarding/schema-lib/alembic.ini /opt/epm/host-agent-onboarding/lib/alembic.ini
  fi
fi
for f in dataset.json seed.py; do
  if [ -f \"/opt/epm/h07-onboarding/demo/\$f\" ]; then
    mv -f \"/opt/epm/h07-onboarding/demo/\$f\" \"/opt/epm/h07-onboarding/schema-lib/demo/\$f\"
  fi
done
rmdir /opt/epm/h07-onboarding/demo 2>/dev/null || true
chmod 0755 /opt/epm/h07-onboarding/candidate_onboarding.py
/opt/epm/python/bin/python3 - << \"PY\"
import json, os
from pathlib import Path
auth_dir = Path(os.environ[\"AUTH_DIR\"])
qual = json.loads((auth_dir / \"qualification.json\").read_text(encoding=\"utf-8\"))
dep = qual[\"deployment\"]
rel = qual[\"releases\"][0]
cfg = {
    \"deployment_id\": dep[\"deployment_id\"],
    \"host_id\": qual[\"host_id\"],
    \"domain\": dep.get(\"custom_domain\") or os.environ[\"TARGET_DOMAIN\"],
    \"release_id\": rel[\"release_id\"],
    \"release_digest\": rel[\"digest\"],
    \"eligible_emails\": qual[\"eligible_emails\"],
    \"filesystem_identity\": os.environ[\"TARGET_DISK_UUID\"],
    \"profile_ref\": os.environ[\"TARGET_PROFILE_REF\"],
    \"admin_db\": \"/srv/epm/data/host/h0312-identity/admin.sqlite\",
    \"auth_dir\": str(auth_dir),
    \"inventory_db\": \"/srv/epm/data/host/h07-onboarding/inventory.sqlite\",
    \"host_inventory_db\": os.environ[\"HOST_INVENTORY_DB\"],
    \"application_dir\": \"/opt/epm/h07-onboarding/schema-lib\",
    \"backup_proxy_config\": \"/etc/epm/backup-proxy.json\",
    \"controller_socket\": \"/run/epm-h07-onboarding/controller.sock\",
    \"inbox_file\": os.environ[\"INBOX_FILE\"],
}
p = Path(os.environ[\"ONBOARDING_CONFIG\"])
p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
p.write_text(json.dumps(cfg, indent=2) + \"\\n\", encoding=\"utf-8\")
p.chmod(0o600)
PY
for pair in \"epm-h07-capacity:capacity\" \"epm-h07-controller:controller\" \"epm-h07-worker:worker\" \"epm-h07-test-sender:test-sender\"; do
  svc=\"\${pair%%:*}\"
  cmd=\"\${pair#*:}\"
  cat > \"/etc/systemd/system/\${svc}.service\" << UNIT
[Unit]
Description=EPM hosted onboarding (\${cmd})
After=network-online.target

[Service]
Type=simple
ExecStart=/opt/epm/host-agent-onboarding/bin/python -B /opt/epm/h07-onboarding/candidate_onboarding.py --config \${ONBOARDING_CONFIG} \${cmd}
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT
done
systemctl daemon-reload
systemctl restart epm-h07-capacity.service epm-h07-controller.service epm-h07-worker.service epm-h07-test-sender.service
systemctl is-active epm-h07-capacity.service epm-h07-controller.service epm-h07-worker.service epm-h07-test-sender.service
'"
    say "Onboarding services updated and active."
  else
    SKIPPED+=("Deploy onboarding services to ${TARGET_VM}")
  fi
else
  say "Verifying H07 onboarding services and qualification config on ${TARGET_VM} (read-only)..."
  note "Pass --sync-services only when intentionally deploying updated onboarding scripts."
  _ssh_host "sudo AUTH_DIR='${AUTH_DIR}' ONBOARDING_CONFIG='${ONBOARDING_CONFIG}' bash -lc '
set -eu
test -f \"\${AUTH_DIR}/qualification.json\" || { echo \"Missing \${AUTH_DIR}/qualification.json — H07 must be enabled on this host first.\" >&2; exit 1; }
test -f \"\${ONBOARDING_CONFIG}\" || { echo \"Missing \${ONBOARDING_CONFIG}\" >&2; exit 1; }
systemctl is-active epm-h07-capacity.service epm-h07-controller.service epm-h07-worker.service epm-h07-test-sender.service
'"
  say "All four H07 onboarding services are active."
fi
pause "Press Enter to continue to qualification allowlist update"

# ── Stage 3: Add email to qualification.json & reload Admin/Central ───────
stage "Allowlist ${OPERATOR_EMAIL} in qualification.json & reload Admin"
say "Adding ${OPERATOR_EMAIL} to ${AUTH_DIR}/qualification.json and"
say "reloading epm-ingress-projection + epm-h03-identity (keeping live email 403)."
if [[ "$REQUIRE_ADMIN_BACKUP" == "true" ]]; then
  note "Pilot 0 safety: a fresh Admin control recovery point will be verified before restarting Admin."
fi
if confirm "Update qualification.json with ${OPERATOR_EMAIL} and reload Admin?"; then
  _ssh_host "sudo OPERATOR_EMAIL='${OPERATOR_EMAIL}' AUTH_DIR='${AUTH_DIR}' ONBOARDING_CONFIG='${ONBOARDING_CONFIG}' TARGET_DOMAIN='${TARGET_DOMAIN}' REQUIRE_ADMIN_BACKUP='${REQUIRE_ADMIN_BACKUP}' bash -s" <<'REMOTE'
set -eu
if [[ "$REQUIRE_ADMIN_BACKUP" == "true" ]]; then
  echo "Verifying fresh clean Admin control recovery point in admin-recovery.sqlite before restart..."
  /opt/epm/host-agent-onboarding/bin/python -B - << 'PY'
import json, os, sys
from pathlib import Path
sys.path.insert(0, "/opt/epm/h07-onboarding")
import candidate_onboarding as co
import candidate_protection as cp
cfg = co.CandidateOnboardingConfig.from_dict(
    json.loads(Path(os.environ["ONBOARDING_CONFIG"]).read_text(encoding="utf-8"))
)
point_id, verified_at = cp.verify_admin_control_point(cfg, co.now_ms)
print(f"Verified Admin control recovery point={point_id} verified_at={verified_at}")
PY
fi
/opt/epm/python/bin/python3 - << 'PY'
import json, os
from pathlib import Path
email = os.environ["OPERATOR_EMAIL"].strip().lower()
for path_str in (f"{os.environ['AUTH_DIR']}/qualification.json", os.environ["ONBOARDING_CONFIG"]):
    p = Path(path_str)
    if not p.is_file():
        continue
    data = json.loads(p.read_text(encoding="utf-8"))
    emails = list(data.get("eligible_emails", []))
    if email not in emails:
        emails.append(email)
        data["eligible_emails"] = emails
        p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        p.chmod(0o600)
        print(f"Added {email} to {path_str}")
    else:
        print(f"{email} already in {path_str}")
PY
systemctl restart epm-ingress-projection.service
systemctl restart epm-h03-identity.service
for i in $(seq 1 20); do
  code=$(curl -sk -o /dev/null -w "%{http_code}" "https://admin.${TARGET_DOMAIN}/")
  if [[ "$code" == "200" ]]; then
    break
  fi
  sleep 2
done
echo "admin /: $(curl -sk -o /dev/null -w "%{http_code}" "https://admin.${TARGET_DOMAIN}/")"
echo "email-link POST: $(curl -sk -o /dev/null -w "%{http_code}" -X POST "https://login.${TARGET_DOMAIN}/auth/email-link")"
REMOTE
else
  SKIPPED+=("Add ${OPERATOR_EMAIL} to qualification.json and reload Admin")
fi
pause "Press Enter to open the Admin portal"

# ── Stage 4: Submit Add Operator in Admin UI ──────────────────────────────
stage "Submit 'Add operator' in Admin portal"
open_url "https://admin.${TARGET_DOMAIN}/"
step "Sign in to Admin if prompted."
step "Click 'Add operator' and enter:"
note "  Display name:    ${OPERATOR_SLUG}"
note "  Invited email:   ${OPERATOR_EMAIL}"
note "  Workspace slug:  ${OPERATOR_SLUG}"
note "  Support contact: dctech92130@gmail.com"
note "  Initial data:    Empty workspace or Sample portfolio"
step "Click 'Review assignment', then 'Create and invite'."
pause "Press Enter after submitting 'Create and invite' in Admin"

# ── Stage 5: Wait for local-inbox claim URL & verify first claim ──────────
stage "Retrieve claim URL & verify first login"
say "Waiting for provisioning, off-host recovery verification, and local-inbox delivery for ${OPERATOR_SLUG} (${OPERATOR_EMAIL}) (up to ~6 min)..."
CLAIM_URL=""
LAST_STATUS=""
for attempt in $(seq 1 75); do
  POLL_OUT=$(_ssh_host "sudo OPERATOR_SLUG='${OPERATOR_SLUG}' INBOX_FILE='${INBOX_FILE}' /opt/epm/python/bin/python3 -c '
import json, os, sqlite3
from pathlib import Path
slug = os.environ[\"OPERATOR_SLUG\"]
p = Path(os.environ[\"INBOX_FILE\"])
if p.is_file():
    for item in reversed(json.loads(p.read_text(encoding=\"utf-8\"))):
        if item.get(\"workspace_slug\") == slug and item.get(\"claim_url\"):
            print(\"URL:\" + item[\"claim_url\"])
            raise SystemExit(0)
db = sqlite3.connect(\"file:/srv/epm/data/host/h0312-identity/admin.sqlite?mode=ro\", uri=True)
db.row_factory = sqlite3.Row
op = db.execute(\"SELECT operator_id, setup_state FROM operators WHERE workspace_slug=?\", (slug,)).fetchone()
if not op:
    print(\"STATUS:Waiting for operator record in admin.sqlite...\")
    raise SystemExit(0)
job = db.execute(\"SELECT operation_id, state, stage FROM provisioning_jobs WHERE operator_id=? ORDER BY rowid DESC LIMIT 1\", (op[\"operator_id\"],)).fetchone()
ev = db.execute(\"SELECT safe_summary FROM operation_events WHERE operation_id=? ORDER BY sequence DESC LIMIT 1\", (job[\"operation_id\"],)).fetchone() if job else None
out = db.execute(\"SELECT state, claim_phase FROM invitation_outbox WHERE operation_id=? ORDER BY rowid DESC LIMIT 1\", (job[\"operation_id\"],)).fetchone() if job else None
stages = [\"reserve\", \"prepare\", \"initialize\", \"verify\", \"protect\"]
stage = job[\"stage\"] if job else \"queued\"
state = job[\"state\"] if job else op[\"setup_state\"]
pending = stages[stages.index(stage):] if stage in stages and state != \"succeeded\" else []
if state == \"succeeded\":
    out_state = out[\"state\"] if out else \"queued\"
    pending_desc = f\"Invitation delivery ({out_state})\"
else:
    pending_desc = \" -> \".join(pending) if pending else stage
summary = ev[\"safe_summary\"] if ev else op[\"setup_state\"]
print(f\"STATUS:[{stage} · {state}] Latest: {summary} | Pending: {pending_desc}\")
'" 2>/dev/null | grep -E '^(URL|STATUS):' | tail -n 1 || true)
  if [[ "$POLL_OUT" == URL:* ]]; then
    CLAIM_URL="${POLL_OUT#URL:}"
    break
  fi
  if [[ "$POLL_OUT" == STATUS:* ]]; then
    CUR_STATUS="${POLL_OUT#STATUS:}"
    if [[ "$CUR_STATUS" != "$LAST_STATUS" ]] || (( attempt % 6 == 0 )); then
      say "  ${CUR_STATUS}"
      LAST_STATUS="$CUR_STATUS"
    fi
  elif (( attempt % 6 == 0 )); then
    say "  Still waiting for ${OPERATOR_SLUG} (${attempt}/75)..."
  fi
  sleep 5
done

if [[ -z "$CLAIM_URL" ]]; then
  warn "Claim URL did not appear in ${INBOX_FILE} yet. Check Admin setup progress for ${OPERATOR_SLUG}."
  SKIPPED+=("Retrieve claim URL for ${OPERATOR_SLUG} from ${INBOX_FILE}")
else
  say ""
  say "One-time claim URL for ${OPERATOR_SLUG} (${OPERATOR_EMAIL}):"
  printf '  %s%s%s\n\n' "$GREEN" "$CLAIM_URL" "$RESET"
  if [[ "$OFFER_OPEN_CLAIM" == "true" ]]; then
    if confirm "Open the claim URL in your browser now?"; then
      open_url "$CLAIM_URL"
    fi
    step "Sign in with ${OPERATOR_EMAIL} in regular Chrome and confirm https://${OPERATOR_SLUG}.${TARGET_DOMAIN}/ loads."
  else
    warn "Do NOT open this claim URL in your own Admin browser — send it directly to ${OPERATOR_EMAIL}."
    step "Share the one-time claim URL above with ${OPERATOR_EMAIL} so they can claim https://${OPERATOR_SLUG}.${TARGET_DOMAIN}/."
  fi
  if confirm "Check current operator & invitation state in admin.sqlite now?"; then
    _ssh_host "sudo OPERATOR_SLUG='${OPERATOR_SLUG}' /opt/epm/python/bin/python3 - << 'PY'
import os, sqlite3
slug = os.environ[\"OPERATOR_SLUG\"]
con = sqlite3.connect(\"file:/srv/epm/data/host/h0312-identity/admin.sqlite?mode=ro\", uri=True)
con.row_factory = sqlite3.Row
op = con.execute(
    \"SELECT operator_id, workspace_slug, setup_state, revision, email_key, subject FROM operators WHERE workspace_slug=?\",
    (slug,),
).fetchone()
print(\"operator:\", dict(op) if op else None)
if op:
    inv = con.execute(
        \"SELECT invitation_id, state, claimed_subject FROM invitations WHERE operator_id=? ORDER BY rowid DESC LIMIT 1\",
        (op[\"operator_id\"],),
    ).fetchone()
    print(\"invitation:\", dict(inv) if inv else None)
PY"
  fi
fi

finish
