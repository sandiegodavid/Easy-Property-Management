# Host Services, Networking, Security Headers & Containment

This guide covers operating the `systemd` host service graph, `epm-backup-proxy.service`, `epm-host-guardian.service`, Caddy/nftables/egress projection, live HTTP security header verification, and emergency containment on `epm-h02-host`.

---

## 1. Production Systemd Service Graph

All host daemons run under dedicated unprivileged OS identities with dropped capabilities, isolated `LoadCredential` secrets (never in argv/env or containers), and zero read access to operator business data or another service's credentials.

| Unit | Role |
| --- | --- |
| `epm-gateway.service` | Caddy `v2.11.9` running as unprivileged `User=epm-caddy` listening via private Unix admin socket; fail-closed exact host/method allowlists; `notify` readiness; reads only the generated Caddy projection (`/run/epm-projections/caddy/config.json`) produced by root-owned `epm-ingress-projection.service` / `service_runtime`. |
| `epm-tunnel.service` | `cloudflared` `2026.10.7`; receives exact 3-field Tunnel JSON via `LoadCredential` at `/run/credentials/epm-tunnel.service/tunnel.json`; exact routing + deny catch-all. |
| `epm-backup-proxy.service` | Dedicated user `epm-backup-proxy` (`uid=940`); receives R2 creds via `LoadCredential=r2.json:/etc/epm/secrets/r2.json`; listens on `/run/epm-backup-proxy/backup-proxy.sock`; resolves caller R2 prefix strictly via kernel `SO_PEERCRED` UID → `/srv/epm/data/host/backup-proxy/inventory.sqlite`. Zero dependency on Admin or ingress. |
| `epm-host-guardian.service` | Live `HostAgent` supervision (`--registry /srv/epm/data/host/stops --config /etc/epm/host-services.json`); verifies containers against `inventory.sqlite`, Caddy `Gateway`, and `ext4 prjquota`; stops containers on drift/uncertainty. |
| `epm-h03-identity.service` | Runs the shared `epm-pilot0-admin:<release>` container (`admin.stedana.com` + `login.stedana.com`, selected via `EPM_ADMIN_IMAGE_SHA`), projects `v3` Admin/Central/Operator routes, and relays UID-authenticated Admin source-inspection reads. |
| `epm-h07-{capacity,controller,worker,test-sender}.service` | H07 automated Add Operator daemons: periodic capacity publisher (`capacity_observer.py`), container/network controller, async claim/provisioning worker, and local-inbox/outbox sender (live transactional email disabled on Pilot 0). |
| `epm-ingress-projection.service` | Prerequisite unit that regenerates protected Caddy/Tunnel/egress projections atomically (`ProjectionPublisher`, root `0640`, fsynced) after network setup. |
| `google-cloud-ops-agent.service` | Ships host metrics and redacted structured JSON logs to GCP Cloud Monitoring & Cloud Logging. |

### Implemented `STORAGE-001` R2 Evidence Units (Pending Live Worker Rollout)

Defined in `app/modules/host_agent/infrastructure/host_services.py` and locally verified; activate on Pilot 0 after deploying the Cloudflare Create-Only Evidence Worker (`application/deploy/hosted-mvp/cloudflare/evidence-worker/`) and passing `qualify_storage_001_1_live.py`:

| Unit | Role |
| --- | --- |
| `epm-r2-cred-issuer.service` | Isolated credential issuer minting per-operator short-lived R2 temp credentials and Ed25519 Worker tokens. |
| `epm-blob-proxy.service` | `SO_PEERCRED`-fenced streaming proxy (zero plaintext/R2 credentials in Operator containers) enforcing reloadable rate limits (`/etc/epm/blob-proxy-policy.json`), durable two-phase `blob-reservations.sqlite`, and 4-leg `transfer-metrics.sqlite`. |
| `epm-evidence-gc-reader.service` & `epm-evidence-gc.{service,timer}` | Fenced 7-day-grace orphan blob sweep verifying `committing` leases, signed `evidence-refs.json`, and live/`prior-N` business references. |
| `epm-storage-alerts.{service,timer}` | Evaluates per-operator R2 storage/egress alerts (`100 GB` / `500 GB`) and combined GCP + Cloudflare gross spend budget badges (`/api/admin/storage-budget`). |

### Inspect live host processes

The Admin/Central container runs under `epm-h03-identity.service`. Its supervisor
launches the source-inspection relay and identity egress process. Operator containers
are named `epm-op-<slug>`. The backup runner is a scheduled oneshot job. Consult the
[backup ownership table](backup-restore-and-maintenance.md#capture-ownership) for its
schedule. Measure resource headroom on the host before capacity changes:

```bash
gcloud compute ssh "$INSTANCE" --project="$PROJECT_ID" --zone="$ZONE" --tunnel-through-iap \
  --command='sudo ps -eo pid,ppid,user:18,%cpu,%mem,rss,stat,args --sort=-rss | head -30; sudo docker ps --format "table {{.Names}}\t{{.Image}}\t{{.Status}}"; free -h'
```

---

## 2. `service_runtime` CLI & Networking Invariants

The `service_runtime` CLI runs from `/opt/epm/host-agent/bin/python` against root-owned `/etc/epm/host-services.json` (`0600` in `0700` dir):

```bash
sudo /opt/epm/host-agent/bin/python -B \
  -m app.modules.host_agent.infrastructure.service_runtime <action> \
  --config /etc/epm/host-services.json
```

- **Actions:** `network` (applies `br_netfilter` sysctls + `nftables` dual-stack bridge policy), `refresh` (regenerates protected projections), `verify` / `verify-shared` (verifies live gateway/firewall/shared-identity state), `contain` (stops exact registered runtimes).
- **Ordered Refresh:** During setup and boot, refreshes run `gateway -> egress -> tunnel` to avoid contention on the exclusive inventory lock.
- **Egress Proxy Policy:** `outbound_hosts` defaults empty with no wildcard support. The proxy admits conventional clear-SNI TLS ClientHello only (rejects ECH, SNI mismatch, redirects, and DNS rebinding), performs no TLS interception, and drops all direct metadata (`169.254.169.254`) or public routes from operator bridges.

---

## 3. Operating `epm-backup-proxy.service`

1. **Fetch R2 credentials into `/etc/epm/secrets/r2.json` (`0600`):**
   ```bash
   sudo PYTHONPATH=/opt/epm/host-agent/lib/python3.14/site-packages \
     /opt/epm/host-agent/bin/python -c \
     "import runpy; runpy.run_path('/opt/epm/app/deploy/hosted-mvp/gcp/install_services.py')['r2_credential']('project-47b72bb7-ba90-42c9-910')"
   ```
2. **Production `/etc/epm/backup-proxy.json` (`0640 root:epm-backup-proxy`):**
   ```json
   {
     "socket": "/run/epm-backup-proxy/backup-proxy.sock",
     "inventory": "/srv/epm/data/host/backup-proxy/inventory.sqlite",
     "deployment_id": "b77f7c7e-c89c-4d44-b337-e8d4f13ee46f",
     "admin_uid": 65532,
     "operator_key_refs": [
       "projects/project-47b72bb7-ba90-42c9-910/locations/us-west1/keyRings/epm-h05-recovery/cryptoKeys/operator-workspace-kek"
     ],
     "control_key_refs": [
       "projects/project-47b72bb7-ba90-42c9-910/locations/us-west1/keyRings/epm-h05-recovery/cryptoKeys/admin-control-kek"
     ]
   }
   ```
   *(Keeping `/srv/epm/data/host/backup-proxy/inventory.sqlite` separate from `/srv/epm/data/host/inventory/inventory.sqlite` lets `epm-gateway.service`'s inventory remain `0600 root:root`.)*
3. **Enable & verify:**
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable --now epm-backup-proxy.service
   sudo systemctl status epm-backup-proxy.service --no-pager
   sudo ls -la /run/epm-backup-proxy/backup-proxy.sock
   ```

---

## 4. Operating `epm-host-guardian.service` & Emergency Containment

- **Inspect containment alerts** (single-line JSON `{"component":"epm-host-guardian","event":"runtime_containment_attention","severity":"critical",...}`):
  ```bash
  sudo journalctl -u epm-host-guardian.service -n 50 --no-pager
  ```
- **Manual emergency stop-all** (requires neither readable inventory nor config; stops all tracked Operator containers via `StopRegistry`):
  ```bash
  sudo /opt/epm/host-agent/bin/python -B \
    -m app.modules.host_agent.infrastructure.supervisor \
    --registry /srv/epm/data/host/stops --contain-all
  ```

---

## 5. Verifying Live HTTP Security Headers

Run after any deployment or gateway refresh (note: use `GET`, not `HEAD`/`-I`, because Caddy rejects `HEAD` with `403`):

```bash
for URL in \
  https://admin.stedana.com/auth/start \
  https://login.stedana.com/auth/status \
  https://admin.stedana.com/api/admin/session; do
  echo "=== $URL ==="
  curl -sS -D - -o /dev/null "$URL" | grep -iE \
    '^(strict-transport-security|permissions-policy|x-content-type-options|content-security-policy|cache-control|referrer-policy):'
done
```

Expected headers:
- `Strict-Transport-Security: max-age=31536000; includeSubDomains`
- `Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=(), usb=()`
- `X-Content-Type-Options: nosniff`
- `Cache-Control: no-store`
- `Referrer-Policy: no-referrer`
- `Content-Security-Policy`: strict `default-src 'none'; ...; frame-ancestors 'none'; base-uri 'none'` (`script-src` only on Admin/Central HTML routes; `img-src 'self' data: blob:; media-src 'self'` on Operator UI for local preview cache & media playback; `form-action 'none'` on JSON API routes; intentionally omitted on Firebase's `/__/auth/handler` and `/__/auth/iframe` so Google/TOTP popups function).
- **Upload & evidence serving (`STORAGE-001.2`):** Hosted upload body caps align to `100 MB + 256 KiB` on `POST /api/files` and `POST /api/condition-observations/{observation_id}/evidence` (`request_body.py`); `/api/files/{file_id}/content` serves `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, and authenticated HTTP `Range` (`206` / `416`) streaming for R2 objects.

The [Operator sign-in update](../design/mvp/operator-sign-in.md) also permits a
single nonce-bound script on the transfer pages. Their CSP pins the destination
origin for the form POST. The `strict-origin` referrer policy sends only the origin
on the cross-origin transfer.

Routine public edge posture checks:
- `GET https://admin.stedana.com/` → `200`
- `GET https://login.stedana.com/__/auth/handler` → `200`
- `GET https://admin.stedana.com/api/admin/session` (anonymous) → `401`
- `POST https://login.stedana.com/auth/email-link` (Pilot 0 email send omitted) → `403`
- Unregistered / retired operator hostnames → `403`
