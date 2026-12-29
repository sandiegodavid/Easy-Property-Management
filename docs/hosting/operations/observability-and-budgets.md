# Observability, Redacted Logging, Alerts & `$250/mo` Budget

> [Planned AI operations](../../active/ai/observability-and-economics.md) reuse HOSTED-001 logging and alerts. Track inference, evaluation and incremental capacity separately. The proposed additional envelope is not spending authority or a change to the current $250 budget.

This guide documents the live GCP Cloud Logging, Cloud Monitoring, Ops Agent, alerting, and `$250/month` before-credit budget configuration for `project-47b72bb7-ba90-42c9-910` (`epm-h02-host`).

See [README.md](README.md) for environment variables (`$PROJECT_ID`, `$PROJECT_NUMBER`, `$BILLING_ACCOUNT`, `$SUPPORT_EMAIL`).

---

## 1. Redacted Structured JSON Logs & Secret-Leak Audit

Hosted services emit single-line JSON log records formatted by `app.platform.hosted_logging` (`component`, `event`, `severity`, `timestamp_ms`, redacted fields).

1. **Inspect guardian containment & recovery alert streams:**
   ```bash
   sudo journalctl -u epm-host-guardian.service -n 50 --no-pager
   sudo journalctl -u epm-h03-identity.service --grep="hosted_recovery_alert" -n 50 --no-pager
   ```
2. **Audit host logs for zero unredacted tokens/cookies:**
   ```bash
   sudo journalctl -u 'epm-*' --since "24 hours ago" --no-pager \
     | python3 -c '
   import re, sys
   pat = re.compile(r"(__Host-[A-Za-z0-9_.-]+=(?!\[REDACTED\])|Bearer (?!\[REDACTED\])|eyJ[A-Za-z0-9_-]{8,}\.)")
   hits = [line.rstrip("\n") for line in sys.stdin if pat.search(line)]
   if hits:
       print(f"WARNING: {len(hits)} unredacted token/cookie line(s) found", file=sys.stderr)
       sys.exit(1)
   print("OK: zero unredacted token/cookie patterns found")
   '
   ```
3. **Local regression gate:**
   ```bash
   cd application
   PYTHONPATH=apps/server .venv/bin/pytest \
     apps/server/app/modules/hosted_access/tests/test_h06_security_headers_and_logging.py
   ```

---

## 2. Live GCP Control-Plane Observability & Budget Provisioning

### 2.1 APIs, IAM, 30-Day Retention & 3 Log-Based Metrics

```bash
SA="epm-h02-host@${PROJECT_ID}.iam.gserviceaccount.com"

gcloud services enable logging.googleapis.com monitoring.googleapis.com billingbudgets.googleapis.com \
  --project="$PROJECT_ID"

gcloud projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:${SA}" --role="roles/logging.logWriter" --quiet
gcloud projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:${SA}" --role="roles/monitoring.metricWriter" --quiet

gcloud logging buckets update _Default --location=global --retention-days=30 --project="$PROJECT_ID"

gcloud logging metrics create epm_hosted_recovery_alerts \
  --description="Hosted recovery overdue/failure alerts (H05/H06)" \
  --log-filter='(jsonPayload.event="hosted_recovery_alert" OR textPayload:"hosted_recovery_alert") AND severity>=WARNING AND NOT textPayload:"\"backup_recovered\""' \
  --project="$PROJECT_ID"

gcloud logging metrics create epm_host_guardian_containment \
  --description="Host guardian container containment events (H02/H06)" \
  --log-filter='jsonPayload.event="runtime_containment_attention" OR textPayload:"runtime_containment_attention"' \
  --project="$PROJECT_ID"

# Ops Agent does not export GCE inode % used; use a 3rd log-based metric
gcloud logging metrics create epm_host_inode_headroom \
  --description='Host inode utilization > 80% alerts (H06.7)' \
  --log-filter='jsonPayload.event="host_inode_headroom_alert" OR textPayload:"host_inode_headroom_alert"' \
  --project="$PROJECT_ID"
```

### 2.2 Notification Channel, Uptime Check & `$250/mo` Before-Credit Budget

> **Gotcha:** `gcloud billing budgets create` requires `--billing-project="$PROJECT_ID"` (quota project) and `--filter-projects="projects/$PROJECT_NUMBER"` (numeric project number, not string project ID).

```bash
# 1. Owner email notification channel (live ID: 10994584444383148615)
gcloud beta monitoring channels create \
  --project="$PROJECT_ID" \
  --display-name="EPM Pilot 0 Owner Email" \
  --type=email \
  --channel-labels="email_address=$SUPPORT_EMAIL"

# 2. External HTTPS host-loss uptime check (live ID: epm-pilot0-host-heartbeat-LjGDGoURNUM)
gcloud monitoring uptime create epm-pilot0-host-heartbeat \
  --project="$PROJECT_ID" \
  --resource-type=uptime-url \
  --resource-labels="host=stedana.com,project_id=$PROJECT_ID" \
  --protocol=https --path=/ --period=5 --timeout=10

# 3. $250/mo before-credit Billing Budget (live ID: 7b2ec8a9-1f99-4e31-a74b-040623e8d33a)
#    Note: once STORAGE-001.4 R2 Worker is live, Pilot 0 reserves $10/mo for Cloudflare
#    (adjusting the GCP sub-budget to $240/mo) and surfaces combined GCP + Cloudflare gross
#    spend badges via /api/admin/storage-budget and epm-storage-alerts.{service,timer}.
gcloud billing budgets create \
  --billing-account="$BILLING_ACCOUNT" \
  --billing-project="$PROJECT_ID" \
  --display-name='EPM Pilot 0 Monthly Gross Spend ($250)' \
  --budget-amount=250USD \
  --filter-projects="projects/$PROJECT_NUMBER" \
  --credit-types-treatment=exclude-all-credits \
  --threshold-rule=percent=0.5 \
  --threshold-rule=percent=0.8 \
  --threshold-rule=percent=1.0
```

### 2.3 Live Cloud Monitoring Alert Policies (7 Policies)

All 7 policies are generated by `cloud_plan.observability_plan(...)` and attached to channel `10994584444383148615` (note: log-based metric filters must include `AND resource.type="gce_instance"`):

| Policy | Signal / Threshold | Live Policy ID |
| --- | --- | --- |
| `backup_alerts` | `epm_hosted_recovery_alerts` (`backup_overdue`, `backup_failed`, `backup_unknown`) | `13238644082096496292` |
| `containment_alerts` | `epm_host_guardian_containment` (`runtime_containment_attention`) | `1453814380948339794` |
| `disk_headroom` | `agent.googleapis.com/disk/percent_used` `> 80%` (excluding read-only `/dev/loop.*` snap mounts) | `9608306146000673870` |
| `inode_headroom` | `epm_host_inode_headroom` (`> 80%` inode utilization) | `10870507054876049767` |
| `memory_headroom` | `agent.googleapis.com/memory/percent_used` `> 85%` | `582520471517413336` |
| `cpu_headroom` | `agent.googleapis.com/cpu/utilization` (`cpu_state!="idle"`, `REDUCE_SUM` per instance) `> 85%` for 10m | `4267280413202838215` |
| `host_loss_heartbeat` | `epm-pilot0-host-heartbeat` `< 1.0` for 5m | `10354216567484543828` |

---

## 3. GCP Ops Agent on `epm-h02-host`

> **Gotcha:** Ops Agent `parse_json` requires `time_format: "%Y-%m-%dT%H:%M:%S.%L%z"` whenever `time_key: time` is configured (emitted by `cloud_plan.ops_agent_config()`).

1. Install the signed `google-cloud-ops-agent` APT package (`2.73.0~ubuntu24.04`) from Google's official signed APT repository (never `curl | bash`).
2. Write `/etc/google-cloud-ops-agent/config.yaml` (`0644`, root-owned) via `install_services.install_ops_agent_config(cloud_plan.ops_agent_config())`.
3. Enable and verify:
   ```bash
   sudo systemctl enable --now google-cloud-ops-agent.service
   sudo systemctl is-active google-cloud-ops-agent.service
   ```
4. Confirm host metrics (`disk/percent_used`, `memory/percent_used`, `cpu/utilization`) and redacted JSON logs arrive in Cloud Monitoring/Logging with zero secrets.
