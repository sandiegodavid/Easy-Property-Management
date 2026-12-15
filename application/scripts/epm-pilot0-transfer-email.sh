#!/usr/bin/env bash
#
# Interactive wizard for transferring an existing Pilot 0 Operator workspace on
# epm-h02-host (stedana.com) from one Gmail (e.g. an onboarding/import Gmail)
# to the real user's Gmail, preserving all business data and workspace IDs.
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
  printf '%s  This wizard transfers an existing Pilot 0 Operator workspace to a new Gmail,\n' "$DIM"
  printf '  revoking prior sessions, rebinding identity in admin.sqlite + access.sqlite,\n'
  printf '  re-issuing an invitation, and completing the new user'\''s Google claim.\n'
  printf '  Stop any time with Ctrl-C and re-run later — saved values are remembered.%s\n' "$RESET"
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

open_url() {
  local url="$1"
  printf '  %s↗ opening%s %s\n' "$GREEN" "$RESET" "$url"
  { if   command -v wslview      >/dev/null 2>&1; then wslview "$url"
    elif command -v explorer.exe >/dev/null 2>&1; then explorer.exe "$url"
    elif command -v xdg-open     >/dev/null 2>&1; then xdg-open "$url"
    elif command -v open         >/dev/null 2>&1; then open "$url"
    else warn "couldn't open a browser; visit it manually: $url"; fi
  } >/dev/null 2>&1 || warn "couldn't open a browser; visit it manually: $url"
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
  printf '\n%s%s  ✓ Pilot 0 Operator email transfer workflow finished%s\n' "$BOLD" "$GREEN" "$RESET"
  (( ${#WRITTEN_ENV[@]} )) && note "saved ${#WRITTEN_ENV[@]} value(s) to $ENV_FILE"
  if (( ${#SKIPPED[@]} )); then
    printf '\n'; warn "still to complete manually:"
    for s in "${SKIPPED[@]}"; do note "  - $s"; done
  fi
  printf '\n'
}

# ──────────────────────────────────────────────────────────────────────────
# STAGES: Pilot 0 Operator email transfer
# ──────────────────────────────────────────────────────────────────────────

TOTAL_STAGES=6

DEFAULT_PROJECT="project-47b72bb7-ba90-42c9-910"
DEFAULT_ZONE="us-west1-b"
DEFAULT_INSTANCE="epm-h02-host"
DEFAULT_BASE_DOMAIN="stedana.com"

die() { printf '\nStopped: %s\n' "$*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || die "Required command missing: $1"; }
valid_gcp_ident() { [[ "$1" =~ ^[a-z0-9][a-z0-9-]{1,62}$ ]]; }
valid_uuid() { [[ "$1" =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ ]]; }
valid_slug() {
  [[ "$1" =~ ^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$ ]] \
    && [[ "$1" != "admin" && "$1" != "login" ]]
}
valid_domain() { [[ "$1" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$ ]]; }
valid_email() { [[ "$1" =~ ^[^[:space:]@]+@[^[:space:]@]+\.[^[:space:]@]+$ ]]; }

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

stage_oauth_and_target_operator() {
  stage "OAuth Allowlist, Connection & Target Operator"
  for tool in gcloud curl; do need "$tool"; done

  if ! confirm "Confirm the new user's exact Google email has been added to the Google OAuth Testing Allowlist?"; then
    local project_hint
    project_hint=$(_existing GCP_PROJECT || true)
    project_hint="${project_hint:-$DEFAULT_PROJECT}"
    warn "Add the new user's exact Google email to GCP Console -> Google Auth Platform -> Audience -> Test users."
    if confirm "Open GCP Google Auth Platform Audience (Test users) in your browser?"; then
      open_url "https://console.cloud.google.com/auth/audience?project=$project_hint"
    fi
    confirm "Confirm the new user's email has now been added to the Google OAuth Testing Allowlist?" \
      || die "Add the new user's email to the Google OAuth Testing Allowlist before continuing."
  fi

  ask GCP_PROJECT "GCP Project ID:" "$DEFAULT_PROJECT"
  valid_gcp_ident "$GCP_PROJECT" || die "Invalid GCP Project ID: $GCP_PROJECT"
  ask GCP_ZONE "GCP Zone:" "$DEFAULT_ZONE"
  valid_gcp_ident "$GCP_ZONE" || die "Invalid GCP Zone: $GCP_ZONE"
  ask GCP_INSTANCE "GCP Host Instance:" "$DEFAULT_INSTANCE"
  valid_gcp_ident "$GCP_INSTANCE" || die "Invalid GCP Instance: $GCP_INSTANCE"
  ask BASE_DOMAIN "Hosted base domain:" "$DEFAULT_BASE_DOMAIN"
  valid_domain "$BASE_DOMAIN" || die "Invalid base domain: $BASE_DOMAIN"
  write_env GCP_PROJECT "$GCP_PROJECT"
  write_env GCP_ZONE "$GCP_ZONE"
  write_env GCP_INSTANCE "$GCP_INSTANCE"
  write_env BASE_DOMAIN "$BASE_DOMAIN"

  printf '\n'
  say "Querying operators in admin.sqlite on $GCP_INSTANCE..."
  vm_ssh "sudo /opt/epm/python/bin/python3 -c '
import sqlite3
conn = sqlite3.connect(\"/srv/epm/data/host/h0312-identity/admin.sqlite\")
for row in conn.execute(
    \"SELECT operator_id, workspace_slug, invited_email, setup_state, subject \"
    \"FROM operators ORDER BY created_at DESC LIMIT 20\"
):
    print(row)
conn.close()
'"

  printf '\n'
  ask OPERATOR_ID "Operator ID to transfer (UUID):"
  valid_uuid "$OPERATOR_ID" || die "Invalid OPERATOR_ID UUID: $OPERATOR_ID"
  ask WORKSPACE_SLUG "Workspace slug:"
  valid_slug "$WORKSPACE_SLUG" || die "Invalid WORKSPACE_SLUG: $WORKSPACE_SLUG"
  ask NEW_EMAIL "New owner Google email:"
  valid_email "$NEW_EMAIL" || die "Invalid email address: $NEW_EMAIL"
  NEW_EMAIL="$(printf '%s' "$NEW_EMAIL" | tr '[:upper:]' '[:lower:]')"

  write_env OPERATOR_ID "$OPERATOR_ID"
  write_env WORKSPACE_SLUG "$WORKSPACE_SLUG"
  write_env NEW_EMAIL "$NEW_EMAIL"
}

stage_pre_transfer_backup() {
  stage "Capture Pre-Transfer Off-Host Backup"
  say "Capturing a fresh off-host backup before modifying identity/access and restarting epm-op-$WORKSPACE_SLUG"
  say "prevents the workspace from entering Degraded state after container restart."

  if confirm "Capture and verify a fresh off-host backup for $WORKSPACE_SLUG now?"; then
    vm_ssh "sudo /opt/epm/python/bin/python3 -B /opt/epm/pilot0/operator_backup_runner.py --slug '$WORKSPACE_SLUG' --operator '$OPERATOR_ID' --force && sudo /opt/epm/python/bin/python3 -B /opt/epm/pilot0/operator_backup_runner.py --verify-admin"
    ok "Pre-transfer backup completed for $WORKSPACE_SLUG."
  else
    die "Transfer requires a verified backup."
  fi
  pause
}

stage_rebind_identity_and_relaunch() {
  stage "Revoke Sessions, Rebind Email in admin.sqlite & access.sqlite, and Relaunch"
  warn "This will revoke all active sessions for $WORKSPACE_SLUG ($OPERATOR_ID), clear the bound subject,"
  warn "set invited_email/email_key to $NEW_EMAIL, and restart the container + identity service."
  confirm "Proceed with revoking sessions and rebinding $WORKSPACE_SLUG to $NEW_EMAIL?" \
    || die "Aborted before modifying admin.sqlite or access.sqlite."

  vm_ssh "sudo bash -s" <<EOF
set -euo pipefail
OPERATOR_ID='$OPERATOR_ID'
WORKSPACE_SLUG='$WORKSPACE_SLUG'
NEW_EMAIL='$NEW_EMAIL'

/opt/epm/python/bin/python3 - "\$OPERATOR_ID" "\$WORKSPACE_SLUG" "\$NEW_EMAIL" <<'PY'
import sqlite3, sys, time

op_id, slug, new_email = sys.argv[1], sys.argv[2], sys.argv[3].strip().lower()
now = int(time.time() * 1000)

ac = sqlite3.connect("/srv/epm/data/host/h0312-identity/admin.sqlite")
ac.execute("BEGIN IMMEDIATE")
row = ac.execute(
    "SELECT workspace_slug, issuer, invited_email, access_epoch, setup_state "
    "FROM operators WHERE operator_id = ?",
    (op_id,),
).fetchone()
assert row, f"Operator {op_id} not found in admin.sqlite"
db_slug, issuer, old_email, current_epoch, setup_state = row
assert db_slug == slug, f"Slug mismatch: expected {db_slug}, got {slug}"
assert setup_state != "retired", f"Cannot transfer retired operator {op_id}"

new_email_key = f"{issuer}:{new_email}"
conflict = ac.execute(
    "SELECT operator_id, workspace_slug FROM operators WHERE email_key = ? AND operator_id != ?",
    (new_email_key, op_id),
).fetchone()
assert conflict is None, f"Email {new_email} is already bound to operator {conflict}"

# The disabled access row is the durable transfer intent. A retry reuses its epoch.
new_epoch = current_epoch if old_email == new_email else current_epoch+1
if old_email == new_email and setup_state != "ready_for_claim":
    raise SystemExit("This address is already assigned.")
oc = sqlite3.connect(f"file:/srv/epm/data/control/{op_id}/access.sqlite?mode=rw",uri=True)
oc.execute("BEGIN IMMEDIATE")
binding=oc.execute("SELECT email_key,access_epoch,effective_access,subject FROM access_meta WHERE id=1 AND operator_id=?", (op_id,)).fetchone()
pending=(new_email_key,new_epoch,"disabled",None)
if binding != pending:
    if old_email == new_email or not binding or binding[:2] != (f"{issuer}:{old_email}",current_epoch):
        raise SystemExit("Unresolved access transfer. Resume with the original destination.")
    oc.execute("UPDATE access_sessions SET revoked_at=? WHERE revoked_at IS NULL",(now,))
    changed=oc.execute(
        "UPDATE access_meta SET email_key=?, subject=NULL, effective_access='disabled', "
        "access_epoch=?, session_generation=session_generation+1, revision=revision+1 "
        "WHERE id=1 AND operator_id=? AND access_epoch=?",
        (new_email_key,new_epoch,op_id,current_epoch))
    if changed.rowcount != 1:
        raise SystemExit("Access changed during transfer.")
oc.commit()
if old_email != new_email:
    changed=ac.execute(
        "UPDATE operators SET invited_email=?, email_key=?, subject=NULL, setup_state='ready_for_claim', "
        "access_epoch=?, revision=revision+1, updated_at=? WHERE operator_id=? AND access_epoch=? AND invited_email=?",
        (new_email,new_email_key,new_epoch,now,op_id,current_epoch,old_email))
    if changed.rowcount != 1:
        raise SystemExit("Assignment changed. Access remains disabled.")
    ac.execute("UPDATE managed_identity_sessions SET revoked_at=?,revision=revision+1 WHERE operator_id=? AND revoked_at IS NULL",(now,op_id))
    ac.execute("UPDATE invitations SET state='revoked', revision=revision+1 WHERE operator_id=? AND state IN ('pending_delivery','sent')",(op_id,))
    ac.commit()
if (ac.execute("SELECT email_key,access_epoch,setup_state,subject FROM operators WHERE operator_id=?",(op_id,)).fetchone() != (new_email_key,new_epoch,"ready_for_claim",None)
    or oc.execute("SELECT email_key,access_epoch,effective_access,subject FROM access_meta WHERE id=1 AND operator_id=?",(op_id,)).fetchone()!=pending):
    raise SystemExit("Transfer not reconciled. Do not send an invitation.")
oc.close()
ac.close()
print(f"Rebound {slug} ({op_id}): {old_email} -> {new_email} (access_epoch={new_epoch})")
PY

chown -R 65532:65532 "/srv/epm/data/host/h0312-identity" "/srv/epm/data/control/\$OPERATOR_ID"
/opt/epm/host-agent/bin/python -B /opt/epm/pilot0/launch_operator.py "\$OPERATOR_ID"
/opt/epm/python/bin/python3 -B /opt/epm/pilot0/operator_backup_runner.py --verify-admin
systemctl restart epm-h03-identity.service
sleep 20
EOF

  ok "Sessions revoked, identity rebound to $NEW_EMAIL, container relaunched, and identity service restarted."
  pause
}

stage_issue_invitation_and_sync() {
  stage "Issue New Invitation & Sync assignment_revision"
  step "In Admin-lite (https://admin.$BASE_DOMAIN/), open $WORKSPACE_SLUG and click 'Issue / reissue invitation' (requires recent MFA)."
  step "Email the single-use claim URL to $NEW_EMAIL from dctech92130@gmail.com with the Pilot 0 disclosure."
  step "Click 'Mark delivered' in Admin-lite."

  if confirm "Open https://admin.$BASE_DOMAIN/ in your browser?"; then
    open_url "https://admin.$BASE_DOMAIN/"
  fi

  if confirm "Sync assignment_revision on $GCP_INSTANCE now? (Run after issuing/delivering invitation)"; then
    stage_pre_transfer_backup
    vm_ssh "sudo /opt/epm/host-agent/bin/python -B /opt/epm/pilot0/launch_operator.py '$OPERATOR_ID' && sudo systemctl restart epm-h03-identity.service && sleep 20"
    ok "Synced assignment_revision and restarted epm-h03-identity.service."
  else
    SKIPPED+=("Sync assignment_revision (launch_operator.py + restart epm-h03-identity.service) after issuing invitation")
  fi
  pause
}

stage_complete_new_claim() {
  stage "Complete Claim for $NEW_EMAIL"
  step "Have the new owner ($NEW_EMAIL) open their claim URL and complete 'Continue with Google'."

  if confirm "Run Pilot 0 manual claim completion binding now? (Only after $NEW_EMAIL completed first Google verification)"; then
    stage_pre_transfer_backup
    vm_ssh "sudo bash -s" <<EOF
set -euo pipefail
OPERATOR_ID='$OPERATOR_ID'

/opt/epm/python/bin/python3 - "\$OPERATOR_ID" <<'PY'
import sqlite3, sys, time

op_id = sys.argv[1]
now = int(time.time() * 1000)
ac = sqlite3.connect("/srv/epm/data/host/h0312-identity/admin.sqlite")
ac.execute("BEGIN IMMEDIATE")
issuer,key,epoch,sub,changed_at=ac.execute(
    "SELECT issuer,email_key,access_epoch,subject,updated_at FROM operators WHERE operator_id=?",
    (op_id,)).fetchone()
if key != f"{issuer}:$NEW_EMAIL":
    raise SystemExit("Assignment changed before claim completion.")
if not sub:
    verified=ac.execute(
        "SELECT subject FROM managed_identity_sessions WHERE operator_id=? AND issuer=? "
        "AND email_key=? AND purpose='operator' AND revoked_at IS NULL AND issued_at>=? "
        "AND provider_valid_until>? AND revocation_valid_until>? ORDER BY issued_at DESC LIMIT 1",
        (op_id,issuer,key,changed_at,now,now)).fetchone()
    if not verified:
        raise SystemExit("A fresh verified session for the new address is required.")
    sub=verified[0]
    if ac.execute(
        "UPDATE operators SET subject=?, setup_state='active',revision=revision+1,updated_at=? "
        "WHERE operator_id=? AND access_epoch=? AND setup_state='ready_for_claim'",
        (sub,now,op_id,epoch)).rowcount!=1:
        raise SystemExit("Claim is no longer pending.")
    ac.execute(
        "UPDATE invitations SET state='claimed',claimed_issuer=?,claimed_subject=?,claimed_at=?,revision=revision+1 "
        "WHERE operator_id=? AND state IN ('pending_delivery','sent')",
        (issuer,sub,now,op_id))
ac.commit()
oc=sqlite3.connect(f"file:/srv/epm/data/control/{op_id}/access.sqlite?mode=rw",uri=True)
with oc:
    if oc.execute(
        "UPDATE access_meta SET subject=?,effective_access='enabled',revision=revision+1 "
        "WHERE id=1 AND operator_id=? AND email_key=? AND access_epoch=? AND (subject IS NULL OR subject=?)",
        (sub,op_id,key,epoch,sub)).rowcount!=1:
        raise SystemExit("Claim does not match the access store.")
oc.close()
ac.close()
PY

chown -R 65532:65532 "/srv/epm/data/host/h0312-identity" "/srv/epm/data/control/\$OPERATOR_ID"
/opt/epm/host-agent/bin/python -B /opt/epm/pilot0/launch_operator.py "\$OPERATOR_ID"
/opt/epm/python/bin/python3 -B /opt/epm/pilot0/operator_backup_runner.py --verify-admin
systemctl restart epm-h03-identity.service
sleep 20
EOF
    ok "Verified subject bound for $NEW_EMAIL, container relaunched, and identity service restarted."
  else
    SKIPPED+=("Manual claim completion binding after $NEW_EMAIL completes first Google sign-in")
  fi
  pause
}

stage_verify_health_and_ingress() {
  stage "Verify Container Health & Public Ingress"

  say "1. Probing container /health/live and /health/ready..."
  vm_ssh "sudo docker exec 'epm-op-$WORKSPACE_SLUG' /opt/epm/venv/bin/python -c '
import urllib.request
for name in (\"live\", \"ready\"):
    with urllib.request.urlopen(f\"http://127.0.0.1:8081/health/{name}\", timeout=5) as response:
        print(name, response.status, response.read().decode())
'"
  ok "Container /health/live and /health/ready returned 200."

  printf '\n'
  say "2. Checking public HTTPS ingress (https://$WORKSPACE_SLUG.$BASE_DOMAIN/auth/start)..."
  local ingress_headers=""
  ingress_headers="$(curl -sS -D - -o /dev/null "https://$WORKSPACE_SLUG.$BASE_DOMAIN/auth/start" | grep -i -E '^HTTP/|^location:' | tr -d '\r' || true)"
  say "$ingress_headers"
  if [[ "$ingress_headers" == *" 303"* && "$ingress_headers" == *"https://login.$BASE_DOMAIN/auth/start"* ]]; then
    ok "Public HTTPS ingress returned 303 -> https://login.$BASE_DOMAIN/auth/start."
  else
    warn "Unexpected ingress response. Inspect gateway & operator logs:"
    note "  sudo journalctl -u epm-gateway.service --since '5 minutes ago' --no-pager"
    note "  sudo docker logs --since 10m epm-op-$WORKSPACE_SLUG"
  fi
  pause
}

main() {
  if [[ "${1:-}" == --help || "${1:-}" == -h ]]; then
    cat <<'USAGE'
Usage: bash application/scripts/epm-pilot0-transfer-email.sh
Interactive wizard for transferring an existing Pilot 0 Operator workspace on
epm-h02-host (stedana.com) to a new Google email while preserving business data.
USAGE
    return
  fi
  [[ $# == 0 ]] || die "Use --help for usage."
  [[ -t 0 && -t 1 ]] || die "Run interactively in a terminal."

  umask 077
  local start_epoch end_epoch elapsed_min
  start_epoch="$(date +%s)"
  local state_dir
  state_dir="$(state_directory)"
  mkdir -p "$state_dir"
  ENV_FILE="${ENV_FILE_OVERRIDE:-$state_dir/transfer-email.env}"

  banner "EPM · Pilot 0 Transfer Operator Email Wizard"

  stage_oauth_and_target_operator
  stage_pre_transfer_backup
  stage_rebind_identity_and_relaunch
  stage_issue_invitation_and_sync
  stage_complete_new_claim
  stage_verify_health_and_ingress

  end_epoch="$(date +%s)"
  elapsed_min=$(( (end_epoch - start_epoch + 59) / 60 ))
  finish
  say "Operator URL:    https://$WORKSPACE_SLUG.$BASE_DOMAIN/"
  say "Operator ID:     $OPERATOR_ID"
  say "New Owner Email: $NEW_EMAIL"
  say "Elapsed:         ~${elapsed_min} min"
}

main "$@"
