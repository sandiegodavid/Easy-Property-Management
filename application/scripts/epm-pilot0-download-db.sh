#!/usr/bin/env bash
#
# Interactive wizard for downloading a consistent SQLite snapshot of a hosted
# Pilot 0 Operator workspace database (property-management.sqlite) from
# epm-h02-host over IAP SSH/SCP for consented troubleshooting & reproduction.
#
# Everything above the "STAGES" marker is the shared wizard library.

set -euo pipefail

# ──────────────────────────────────────────────────────────────────────────
# Wizard library: consistent interactive UX across EPM wizards.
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
SKIPPED=()

_clear() {
  [[ -t 1 ]] || return 0
  if command -v tput >/dev/null 2>&1; then tput clear; else printf '\033[2J\033[3J\033[H'; fi
}

banner() {
  _clear
  printf '\n%s%s  %s%s\n' "$BOLD" "$BLUE" "$1" "$RESET"
  printf '%s  %s stages%s\n\n' "$DIM" "$TOTAL_STAGES" "$RESET"
  printf '%s  This wizard creates a consistent read-only SQLite snapshot of a hosted\n' "$DIM"
  printf '  Operator'\''s property-management.sqlite on %s, downloads it via IAP SCP,\n' "$DEFAULT_INSTANCE"
  printf '  and cleans up the temporary host file.%s\n' "$RESET"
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
ok()   { printf '  %s✓ %s%s\n' "$GREEN" "$1" "$RESET"; }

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
  local key="$1" prompt="$2" fallback="${3:-}" current input
  current=$(_existing "$key" || true)
  [[ -z "$current" && -n "$fallback" ]] && current="$fallback"
  if [[ -n "$current" ]]; then
    printf '  %s%s%s %s[%s]%s ' "$BOLD" "$prompt" "$RESET" "$DIM" "$current" "$RESET"
  else
    printf '  %s%s%s ' "$BOLD" "$prompt" "$RESET"
  fi
  read -r input || true
  [[ -z "$input" && -n "$current" ]] && input="$current"
  printf -v "$key" '%s' "$input"
}

write_env() {
  local key="$1" value="$2" tmp
  touch "$ENV_FILE"
  tmp=$(mktemp)
  grep -vE "^${key}=" "$ENV_FILE" > "$tmp" || true
  printf '%s=%s\n' "$key" "$value" >> "$tmp"
  mv "$tmp" "$ENV_FILE"
  WRITTEN_ENV+=("$key")
  printf '  %s✓ saved%s %s → %s\n' "$GREEN" "$RESET" "$key" "$ENV_FILE"
}

finish() {
  _clear
  printf '\n%s%s  ✓ Pilot 0 Operator SQLite download finished%s\n' "$BOLD" "$GREEN" "$RESET"
  (( ${#WRITTEN_ENV[@]} )) && note "saved ${#WRITTEN_ENV[@]} value(s) to $ENV_FILE"
  if (( ${#SKIPPED[@]} )); then
    printf '\n'; warn "still to complete manually:"
    for s in "${SKIPPED[@]}"; do note "  - $s"; done
  fi
  printf '\n'
}

# ──────────────────────────────────────────────────────────────────────────
# STAGES: Pilot 0 Operator SQLite snapshot download
# ──────────────────────────────────────────────────────────────────────────

TOTAL_STAGES=3

DEFAULT_PROJECT="project-47b72bb7-ba90-42c9-910"
DEFAULT_ZONE="us-west1-b"
DEFAULT_INSTANCE="epm-h02-host"

die() { printf '\nStopped: %s\n' "$*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || die "Required command missing: $1"; }
valid_gcp_ident() { [[ "$1" =~ ^[a-z0-9][a-z0-9-]{1,62}$ ]]; }
valid_uuid() { [[ "$1" =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ ]]; }
valid_slug() {
  [[ "$1" =~ ^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$ ]] \
    && [[ "$1" != "admin" && "$1" != "login" ]]
}

state_directory() {
  if [[ "$(uname -s)" == Darwin ]]; then
    printf '%s/Library/Application Support/EPM/pilot0-wizard' "$HOME"
  else
    printf '%s/epm/pilot0-wizard' "${XDG_STATE_HOME:-$HOME/.local/state}"
  fi
}

vm_ssh() {
  local remote_cmd="$1"
  gcloud compute ssh "$GCP_INSTANCE" \
    --project="$GCP_PROJECT" \
    --zone="$GCP_ZONE" \
    --tunnel-through-iap \
    --command="$remote_cmd"
}

vm_scp_from() {
  local remote_path="$1" local_path="$2"
  gcloud compute scp "$GCP_INSTANCE:$remote_path" "$local_path" \
    --project="$GCP_PROJECT" \
    --zone="$GCP_ZONE" \
    --tunnel-through-iap
}

stage_consent_and_select_operator() {
  stage "Break-Glass Consent, Connection & Target Operator"
  for tool in gcloud; do need "$tool"; done

  warn "Audited Support Break-Glass Policy (H06 D10):"
  step "Downloading a customer workspace database requires explicit operator consent"
  step "(retained in ticket/log) and deletion of the local copy once troubleshooting ends."
  confirm "Confirm explicit operator consent has been obtained for troubleshooting?" \
    || die "Operator consent is required before downloading workspace data."

  ask GCP_PROJECT "GCP Project ID:" "$DEFAULT_PROJECT"
  valid_gcp_ident "$GCP_PROJECT" || die "Invalid GCP Project ID: $GCP_PROJECT"
  ask GCP_ZONE "GCP Zone:" "$DEFAULT_ZONE"
  valid_gcp_ident "$GCP_ZONE" || die "Invalid GCP Zone: $GCP_ZONE"
  ask GCP_INSTANCE "GCP Host Instance:" "$DEFAULT_INSTANCE"
  valid_gcp_ident "$GCP_INSTANCE" || die "Invalid GCP Instance: $GCP_INSTANCE"
  write_env GCP_PROJECT "$GCP_PROJECT"
  write_env GCP_ZONE "$GCP_ZONE"
  write_env GCP_INSTANCE "$GCP_INSTANCE"

  printf '\n'
  say "Querying operators in admin.sqlite on $GCP_INSTANCE..."
  vm_ssh "sudo /opt/epm/python/bin/python3 -c '
import sqlite3
conn = sqlite3.connect(\"/srv/epm/data/host/h0312-identity/admin.sqlite\")
for row in conn.execute(
    \"SELECT operator_id, workspace_slug, invited_email, setup_state \"
    \"FROM operators ORDER BY created_at DESC LIMIT 20\"
):
    print(row)
conn.close()
'"

  printf '\n'
  ask OPERATOR_ID "Operator ID (UUID):"
  valid_uuid "$OPERATOR_ID" || die "Invalid OPERATOR_ID UUID: $OPERATOR_ID"
  ask WORKSPACE_SLUG "Workspace slug:"
  valid_slug "$WORKSPACE_SLUG" || die "Invalid WORKSPACE_SLUG: $WORKSPACE_SLUG"

  local default_out
  default_out="$HOME/Downloads/${WORKSPACE_SLUG}-$(date +%Y%m%d-%H%M%S).sqlite"
  printf '  %s%s%s %s[%s]%s ' "$BOLD" "Local destination path:" "$RESET" "$DIM" "$default_out" "$RESET"
  read -r LOCAL_OUTPUT_PATH || true
  [[ -z "$LOCAL_OUTPUT_PATH" ]] && LOCAL_OUTPUT_PATH="$default_out"
  [[ -n "$LOCAL_OUTPUT_PATH" && "$LOCAL_OUTPUT_PATH" != *$'\n'* ]] || die "Invalid local path."

  write_env OPERATOR_ID "$OPERATOR_ID"
  write_env WORKSPACE_SLUG "$WORKSPACE_SLUG"
}

cleanup_snapshot() {
  if [[ -n "${LOCAL_PART:-}" ]]; then rm -f -- "$LOCAL_PART"; fi
  if [[ -n "${REMOTE_DIR:-}" ]]; then
    vm_ssh "sudo rm -f '$REMOTE_TMP' '$REMOTE_TMP-journal' && rmdir '$REMOTE_DIR'" || warn "Check $REMOTE_DIR"
  fi
}

stage_snapshot_on_host() {
  stage "Create Consistent SQLite Snapshot on $GCP_INSTANCE"
  umask 077
  REMOTE_DIR="$(vm_ssh 'mktemp -d /tmp/epm-dl.XXXXXXXXXX')"
  [[ "$REMOTE_DIR" =~ ^/tmp/epm-dl\.[a-zA-Z0-9]{10}$ ]] || die "Invalid download directory"
  REMOTE_TMP="$REMOTE_DIR/snapshot.sqlite"
  trap cleanup_snapshot EXIT
  trap 'exit 1' HUP INT TERM

  say "Creating hot-backup snapshot of /srv/epm/data/workspace/$OPERATOR_ID/active/database/property-management.sqlite..."
  say "(Uses sqlite3.Connection.backup() in read-only URI mode so WAL changes are included cleanly.)"

  vm_ssh "bash -s" <<EOF
set -euo pipefail
SSH_UID=\$(id -u)
SSH_GID=\$(id -g)
sudo /opt/epm/python/bin/python3 - '$OPERATOR_ID' '$WORKSPACE_SLUG' '$REMOTE_TMP' "\$SSH_UID" "\$SSH_GID" <<'PY'
import os, sqlite3, sys
from pathlib import Path

op_id, slug, dst_path, uid, gid = sys.argv[1], sys.argv[2], Path(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])

ac = sqlite3.connect("file:/srv/epm/data/host/h0312-identity/admin.sqlite?mode=ro", uri=True)
row = ac.execute("SELECT workspace_slug FROM operators WHERE operator_id = ?", (op_id,)).fetchone()
ac.close()
assert row and row[0] == slug, f"Operator {op_id} / slug {slug} mismatch in admin.sqlite: {row}"

src_path = Path(f"/srv/epm/data/workspace/{op_id}/active/database/property-management.sqlite")
assert src_path.is_file(), f"Database not found: {src_path}"

os.close(os.open(dst_path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600))

src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
dst = sqlite3.connect(str(dst_path))
try:
    src.backup(dst)
    check = dst.execute("PRAGMA quick_check").fetchone()
    assert check and check[0] == "ok", f"PRAGMA quick_check failed: {check}"
finally:
    dst.close()
    src.close()

os.chown(dst_path, uid, gid)
os.chmod(dst_path, 0o600)
print(f"Snapshot ready: {dst_path} ({dst_path.stat().st_size} bytes, quick_check=ok)")
PY
EOF

  ok "Consistent snapshot verified on $GCP_INSTANCE."
}

stage_download_and_cleanup() {
  stage "Download via IAP SCP & Clean Up Host Temp File"
  mkdir -p "$(dirname "$LOCAL_OUTPUT_PATH")"

  say "Downloading $REMOTE_TMP -> $LOCAL_OUTPUT_PATH..."
  LOCAL_PART="$(mktemp "$LOCAL_OUTPUT_PATH.partial.XXXXXXXXXX")"
  vm_scp_from "$REMOTE_TMP" "$LOCAL_PART"
  chmod 0600 "$LOCAL_PART"
  python3 -c '
import sqlite3, sys
from pathlib import Path
if Path(sys.argv[1]).stat().st_size == 0: raise SystemExit("Empty download")
c = sqlite3.connect(Path(sys.argv[1]).resolve().as_uri()+"?mode=ro", uri=True)
res = c.execute("PRAGMA quick_check").fetchone()
c.close()
if not res or res[0] != "ok": raise SystemExit(f"Local quick_check failed: {res}")
import os
os.link(sys.argv[1],sys.argv[2])
print("Local PRAGMA quick_check: ok")
' "$LOCAL_PART" "$LOCAL_OUTPUT_PATH"
  cleanup_snapshot
  trap - EXIT HUP INT TERM

  ok "Downloaded and verified: $LOCAL_OUTPUT_PATH"
  warn "Remember to delete $LOCAL_OUTPUT_PATH once troubleshooting/reproduction is complete."
  pause
}

main() {
  if [[ "${1:-}" == --help || "${1:-}" == -h ]]; then
    cat <<'USAGE'
Usage: bash application/scripts/epm-pilot0-download-db.sh
Interactive wizard for downloading a consistent SQLite snapshot of a hosted
Pilot 0 Operator's property-management.sqlite over IAP SSH/SCP.
USAGE
    return
  fi
  [[ $# == 0 ]] || die "Use --help for usage."
  [[ -t 0 && -t 1 ]] || die "Run interactively in a terminal."

  umask 077
  local state_dir
  state_dir="$(state_directory)"
  mkdir -p "$state_dir"
  ENV_FILE="${ENV_FILE_OVERRIDE:-$state_dir/download-db.env}"

  banner "EPM · Pilot 0 Download Operator SQLite Wizard"

  stage_consent_and_select_operator
  stage_snapshot_on_host
  stage_download_and_cleanup

  finish
  say "Operator:   $WORKSPACE_SLUG ($OPERATOR_ID)"
  say "Local file: $LOCAL_OUTPUT_PATH"
}

main "$@"
