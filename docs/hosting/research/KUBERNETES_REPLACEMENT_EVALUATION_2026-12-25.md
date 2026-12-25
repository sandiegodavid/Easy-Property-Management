# Kubernetes Replacement Evaluation for Hosted EPM (`HOSTED-001`)

- **Date:** 2026-12-25
- **Scope:** Hosted production runtime (`epm-h02-host` / `stedana.com` and candidate `epm-h07-candidate` / `epmdemo.xyz`). Standalone local/demo mode remains filesystem-based and permanently unaffected.
- **Status:** Architecture evaluation & decision record (no code, schema, or infrastructure changes).
- **Related Documents:** [Live Architecture](../ARCHITECTURE.md) · [Architecture & Access Design](../design/mvp/architecture-and-access.md) · [Plans & Budgets](../design/mvp/plans-and-budgets.md) · [Delivery Plan](../design/mvp/delivery-plan.md) · [Pilot 0 Cost & Ops Worksheet](../qualification/reports/PILOT_0_COST_AND_OPS_WORKSHEET.md) · [R2 Evidence Storage Cost Model](../design/mvp/r2-evidence-storage.md#7-cost-model-before-credits-usd)

---

## Executive Verdict

> **Recommendation: Do not migrate the hosted runtime to Kubernetes now.**
>
> Stay on **GCE VMs + Docker Engine + systemd** through Pilot 0 demand validation, `H07` / `STORAGE-001` rollout, and initial paid growth (`H08`–`H09`, first ~50–100 operators across 1–2 VMs). Re-evaluate Kubernetes only when at least two of the concrete scale/architecture triggers in [§6](#6-recommendation--concrete-re-evaluation-triggers) are met.

**Why this is decisive at EPM's current stage:**

1. **Cost regression:** Moving to GKE increases steady-state infrastructure spend by **+$20 to +$50/month at Pilot 0** and **+$100 to +$350/month at 100 operators**, pushing a 100-operator deployment past the **$300/month before-credits** growth target unless you give up GCE Persistent Disk portability.
2. **High rewrite and re-qualification cost:** Replacing the host layer requires rewriting and re-qualifying **~40k–55k LOC** across [`host_agent`](../../../application/apps/server/app/modules/host_agent), [`deploy/hosted-mvp`](../../../application/deploy/hosted-mvp), and [`scripts`](../../../application/scripts) (**91 files** depend on `SO_PEERCRED`, `ext4 prjquota`, `docker`, or `systemd`) — roughly **7.5–12.5 weeks** of engineering and live-GCP security/recovery re-qualification, directly delaying Pilot 0 customer validation ahead of the **January 22, 2027** GCP credits expiry.
3. **Architectural mismatch:** EPM's per-operator **single-writer SQLite**, kernel **`SO_PEERCRED`** zero-credential proxies, and 3-tree **`ext4 prjquota`** ceilings actively clash with Kubernetes' stateless/horizontal primitives. Kubernetes does **not** remove EPM's hardest control-plane, recovery, or tenant-containment logic.

This reinforces the existing design rule in [architecture-and-access.md](../design/mvp/architecture-and-access.md#initial-deployment-and-growth): *reconsider Kubernetes when multi-host scheduling/operations become substantial, especially if `host_agent` starts becoming a general orchestration platform.*

---

## 1. Current Footprint: What Kubernetes Replaces vs. What Stays

EPM's hosted codebase spans **~122k LOC** across hosted server modules, deployment tooling, and operational scripts:

| Codebase Area | Total LOC | Non-Test LOC | K8s Impact |
| --- | ---: | ---: | --- |
| `application/apps/server/app/modules/host_agent` | 26,355 | 16,861 | **Mostly replaced/rewritten** as a K8s API controller + Workload Identity / JWT proxy auth |
| `application/deploy/hosted-mvp` | 22,720 | — | **Mostly replaced/rewritten** (systemd units, Caddy/nftables, GCP host scripts, qualification harnesses) |
| `application/scripts` | 11,268 | — | **Partially replaced** by Helm/Kustomize/GitOps + K8s rollout scripts |
| `application/apps/server/app/modules/hosted_admin` | 20,927 | 14,463 | **Retained** (admission, MFA, H07 state machine, policies, capacity accounting, audit) |
| `application/apps/server/app/modules/hosted_access` | 31,365 | 19,517 | **Retained** (Firebase identity, 5-min revocation, sessions, claim relay, `access.sqlite`) |
| `application/apps/server/app/modules/hosted_recovery` | 9,832 | 2,385 | **Retained** (chunked AES-256-GCM backups, Cloud KMS, Operator step-up restore, R2 refs) |

### Capability-by-Capability Mapping

| Platform Layer | Current Hosted Stack (`epm-h02-host`) | Replaced by Kubernetes? | Practical Reality |
| --- | --- | --- | --- |
| **Container lifecycle & placement** | `host_agent` + Docker Engine (`restart=no`) + `epm-host-guardian.service` | **Mostly yes** (`StatefulSet`, kubelet, scheduler) | Still requires a custom **K8s controller / adapter** so H07's fenced stages (`reserve -> prepare -> initialize -> verify -> protect -> ready`) and `StopRegistry` containment map cleanly to K8s objects. |
| **Multi-host scheduling & node repair** | Manual VM placement + single-host `inventory.sqlite` | **Yes** (K8s's strongest benefit) | High value at **3+ VMs**; provides **zero HA benefit on 1 node** (same VM failure domain). |
| **Exact-host ingress & containment** | Caddy (`epm-gateway.service`) + `epm-ingress-projection` + `cloudflared` | **Partially** (Gateway API / Envoy / Caddy-K8s + `cloudflared` Deployment) | Must still enforce exact host/method allowlists (`403 HEAD`, deny `/admin`, `/__/auth`, `/internal`, WebSocket `Upgrade`) and fail-closed `access_epoch` external containment. |
| **Per-operator isolation & egress** | Dedicated UID/GID, custom `seccomp` ([container_policy.py](../../../application/apps/server/app/modules/host_agent/infrastructure/container_policy.py)), `epm-h02-operator-v1` AppArmor, `10.248.<slot>.0/30` bridge, `nftables` clear-SNI proxy | **Rebuilt, not eliminated** | Replaced by `NetworkPolicy` (GKE Dataplane V2 / Cilium) + egress proxy + `securityContext`. **GKE Autopilot forbids custom seccomp/AppArmor** (forces `RuntimeDefault`). |
| **Per-operator storage & quotas** | Shared ext4 disk + 3 `ext4 prjquota` trees (`workspace` 1 GiB, `control` 64 MiB, `scratch` 1.25 GiB + inode caps) | **Poor fit** | Single-writer SQLite + 10 GiB min GCE PDs + no native 3-tree byte/inode quotas (see [§2](#2-six-architectural-friction-points-specific-to-epm)). |
| **Proxy authentication (`SO_PEERCRED`)** | Host Unix sockets (`epm-backup-proxy`, `epm-blob-proxy`, `recovery-status.sock`, identity relay) bound to kernel UID → `inventory.sqlite` | **Broken — must rewrite** | Host Unix sockets + `SO_PEERCRED` do not span nodes (and are blocked on GKE Autopilot). Must move to per-operator K8s `ServiceAccount` projected JWTs (`TokenReview`) or SPIFFE/mTLS. |
| **H07 onboarding, identity, billing, CSE/R2, recovery** | `hosted_admin`, `hosted_access`, `hosted_recovery`, `STORAGE-001`, `SUB-001`–`003` | **No** | Durable preview/MFA/outbox, 5-min Firebase revocation, Operator step-up restore, `epm-evidence-cse-v1`, Create-Only Worker, and 7-day GC remain 100% EPM-owned. |

---

## 2. Six Architectural Friction Points Specific to EPM

### 2.1 Single-Writer SQLite vs. Kubernetes Storage, Rollouts & Wake Latency

- **No zero-downtime `RollingUpdate` or horizontal replicas:** Each operator owns three single-writer SQLite databases (`property-management.sqlite`, `access.sqlite`, `recovery.sqlite`). Pods must run as single-replica `StatefulSet` (or `Deployment` with `strategy: Recreate`) and preserve `writer.lock` fencing.
- **10 GiB minimum GCE PD fragmentation:** Zonal `pd-balanced` disks on GCP have a **10 GiB minimum** (`$1.00/PVC/month` at `$0.10/GiB-mo`), compared to `2.3125 GiB/operator` (`~$0.23/operator/month`) on today's shared host disk. At 100 operators, per-operator PVCs add **+$70/month** in raw disk waste alone.
- **Loss of 3-tree byte + inode isolation:** EPM enforces separate byte and inode limits on `workspace`, `control`, and `scratch` so business/scratch exhaustion cannot corrupt `access.sqlite` or `recovery.sqlite`.
  - *1 PVC per operator* merges all three trees onto one filesystem, removing independent blast-radius isolation.
  - *3 PVCs per operator* triples storage cost (`$3.00/op/mo`, or `$300/mo` at 100 ops for disks alone) and hits GCP's **128-PD-per-VM limit** at ~40 operators per node.
  - *Node-local LVM / TopoLVM CSI* avoids the 10 GiB PD floor and keeps fast local mounts, **but pins every pod to one node** — forfeiting Kubernetes' automatic cross-node failover (node loss still requires R2 restore, identical to today).
  - *NFS / Filestore* is unsafe for SQLite WAL/POSIX locking and starts at ~$200/month.
- **Slow wake for `H11` idle suspension:** Docker `start` on a local ext4 directory wakes in **1–3 seconds**. Detaching/attaching a GCE Persistent Disk and scheduling a pod takes **15–45 seconds** (and up to **60–90 seconds** on GKE Autopilot when scaling a node), undermining [H11's few-second wake target](../design/mvp/subscriptions-storage-and-runtime.md#idle-workspaces-sessions-and-multiple-devices).

### 2.2 Rewriting the `SO_PEERCRED` Zero-Credential Proxy Boundary

Today, operator containers hold **zero credentials** — not even bearer tokens — to call `epm-backup-proxy`, `epm-blob-proxy`, `recovery-status.sock`, or the Admin source-inspection relay; the Linux kernel authenticates their host UID via `SO_PEERCRED` against `inventory.sqlite`.

In Kubernetes (multi-node or Autopilot), `hostPath` Unix sockets either do not cross nodes or are prohibited. You must replace `SO_PEERCRED` with **per-operator `ServiceAccount` projected short-lived JWTs** (audience-scoped, validated by proxies via K8s `TokenReview` + ServiceAccount-to-`operator_id` binding) or mTLS/SPIFFE. While clean and cloud-native, it touches every hosted proxy client/server and requires full cross-tenant spoofing re-qualification.

### 2.3 Control-Plane SQLite (`admin.sqlite`) Still Is Not HA

Placing `epm-pilot0-admin` in Kubernetes does not make `admin.sqlite` or `admin-recovery.sqlite` multi-replica or zero-downtime. Achieving true control-plane HA in Kubernetes requires also migrating `admin.sqlite` to a managed relational database (e.g., Cloud SQL Postgres, adding **+$50 to +$150/month** plus schema/transaction rework).

### 2.4 Observability & Logging Cost Creep

Today, `google-cloud-ops-agent` on a single VM stays at **$0–$5/month**. GKE system namespaces (`kube-system`, Dataplane V2/Cilium, kubelet, audit logs, Managed Prometheus) emit significantly higher telemetry volume, typically adding **+$15 to +$40/month** unless actively filtered and budgeted.

### 2.5 Staging/Candidate Parity & the GKE Free-Tier Cliff

GCP's standing GKE Free Tier provides **$74.40/month** covering **one** Zonal Standard or Autopilot cluster control plane per billing account:

- Adding a second cluster for candidate/staging qualification (replacing today's stopped-when-idle `epm-h07-candidate` VM) immediately costs **+$74.40/month**.
- Upgrading production to a **Regional** (multi-zone HA) control plane forfeits the free-tier credit and costs **+$74.40/month**.
- Sharing one cluster via namespaces avoids the fee, but weakens cluster/CNI/CSI upgrade isolation between candidate and production.

### 2.6 Local Development & Qualification Drift

Today's [`deploy/hosted-mvp/local-test`](../../../application/deploy/hosted-mvp/local-test) Docker Compose stack exercises the same container/socket lifecycle primitives used in production. Switching hosted production to Kubernetes forces either a heavier local `kind`/`k3d` loop or permanent maintenance of **two divergent runtime adapters** (Docker locally vs. Kubernetes in production).

---

## 3. Monthly Cloud Cost Comparison (Before Promotional Credits, `us-west1`)

Grounded in [PILOT_0_COST_AND_OPS_WORKSHEET.md](../qualification/reports/PILOT_0_COST_AND_OPS_WORKSHEET.md), [r2-evidence-storage.md §7.3](../design/mvp/r2-evidence-storage.md#73-monthly-combined-storage-backup--egress-cost-by-scale), and GCP pricing (`e2-standard-2` = `$48.91/mo`, `e2-standard-4` = `$97.82/mo`, `pd-balanced` = `$0.10/GiB-mo` with `10 GiB` min PVC, GKE control plane = `$74.40/mo` with 1 Zonal/Autopilot Free Tier credit, GKE Autopilot = `$0.0445/vCPU-hr` + `$0.0049225/GiB-hr`). All totals include `STORAGE-001` (R2 + `$5/mo` Worker + Cloud KMS + Standard-tier egress: `~$6/mo` Pilot 0, `~$19–$28/mo` 100 ops Typical).

| Architecture Option | Pilot 0<br>*(10 warm ops)* | 100 Ops — All Warm<br>*(20 active, 80 warm)* | 100 Ops — With H11 Suspend<br>*(40 warm, 60 suspended)* | Budget Fit & Notes |
| --- | ---: | ---: | ---: | --- |
| **Current: GCE VM + Docker + systemd** *(Baseline)* | **~$61–$68/mo** | **~$245–$285/mo**<br>*(1× `e2-std-8` or 2× `e2-std-4`, 300 GiB disk)* | **~$150–$185/mo**<br>*(1× `e2-std-4`, 300 GiB disk)* | **Fits both `$250/mo` launch and `$300/mo` 100-op budgets.** Candidate VM costs `$0` when stopped. |
| **K1: GKE Standard (Zonal, 1 cluster, GCE PD PVCs)** | **~$85–$115/mo**<br>*(1× `e2-std-2/4` + 10× 10 GiB PVCs + logs)* | **~$350–$485/mo**<br>*(2–3× `e2-std-4` w/ ~25% K8s RAM tax + 100× 10 GiB PVCs `$100` + logs)* | **~$290–$370/mo**<br>*(2× `e2-std-4` + `$100` PVCs billed while scaled to 0)* | **Exceeds `$300/mo` 100-op budget.** Add **+$74.40/mo** for 2nd staging cluster or Regional HA; add **+$18–$25/mo** if using GCLB instead of Cloudflare Tunnel. |
| **K1b: GKE Standard + Local LVM CSI (no per-op PDs)** | **~$75–$100/mo** | **~$280–$370/mo**<br>*(shared 300 GiB node disk, ~25% K8s RAM tax)* | **~$210–$275/mo** | Saves `~$70/mo` on PVCs, **but loses cross-node failover** and adds CSI/LVM maintenance overhead. |
| **K2: GKE Autopilot (Bursting floor `50m` CPU / `256 MiB` RAM)** | **~$83–$105/mo**<br>*(shared `~$40` + 10 ops `$25` + PVCs `$12` + R2)* | **~$430–$645/mo**<br>*(100 ops @ `$2.52–$4.25/op` + `$100` PVCs + `$60` shared)* | **~$280–$340/mo**<br>*(40 warm ops + `$100` PVCs + `$60` shared)* | **Most expensive for warm pods**; blocks `hostPath`/Unix sockets/custom seccomp; **20–90s** cold wake breaks H11 UX. |
| **K3: Self-Managed `k3s` on GCE VMs** | **~$65–$75/mo** | **~$255–$310/mo**<br>*(shared disk + LVM/local-path)* | **~$165–$205/mo** | Lowest K8s infra bill (`$0` control-plane fee even for staging), **but worst ops ROI**: full rewrite + self-managed K8s/etcd/CNI upgrades. |

> **Cost takeaway:** Because each operator container is a lightweight `~128–256 MiB` Python/SQLite runtime, Kubernetes' fixed overheads (~22–30% per-node system RAM reservation, `10 GiB` minimum GCE PD floor, logging noise, and `$74.40/mo` cluster fee beyond cluster #1) add **30%–120% infrastructure overhead** across the 10–100 operator range.

---

## 4. Engineering & Re-Qualification Effort Estimate

EPM has already completed **6/6 live GCP launch-day gates** ([H06.10 Exit Review](../qualification/reports/HOSTED_MVP_H06_10_EXIT_REVIEW.md)) and implemented `H07`, `STORAGE-001`, and `SUB-001`–`003`. Replacing the host layer with Kubernetes requires rebuilding **and re-qualifying** every security, isolation, and recovery guarantee:

| Workstream | Concrete Deliverables | Est. Effort *(1 Senior Eng, AI-Assisted)* | Risk |
| --- | --- | ---: | --- |
| **1. Proxy Auth & Tenant Identity** | Replace `SO_PEERCRED` + `inventory.sqlite` UID lookup across `epm-backup-proxy`, `epm-blob-proxy`, `epm-r2-cred-issuer`, `recovery-status`, and Admin source relay with per-operator K8s `ServiceAccount` projected JWTs (`TokenReview`) or mTLS. | **1.5 – 2.5 weeks** | **High** *(cross-tenant boundary)* |
| **2. Storage, Quotas & SQLite Fencing** | Implement GCE PD CSI or TopoLVM/ext4 quota strategy; preserve single-writer `writer.lock`, `incarnation-N`/`prior-N` restore, and streamed export spool (`STORAGE-001` §4.4); re-qualify physical byte/inode exhaustion behavior. | **1.5 – 2.5 weeks** | **High** *(WAL/data-loss risk)* |
| **3. K8s Provisioning Controller** | Replace `host_agent` Docker/systemd execution (`assignment_controller`, `supervisor`, `capacity_observer`, `host_services`) with a K8s API controller managing Namespace/SA/PVC/StatefulSet/NetworkPolicy/HTTPRoute while preserving H07 idempotency, monotonic fences, and `Checking outcome` reconciliation. | **1.5 – 2.5 weeks** | **Medium–High** |
| **4. Ingress, Containment & Egress** | Replace Caddy + `nftables` bridges with Gateway API / Envoy (or Caddy-K8s) + `cloudflared` Deployment + Cilium/Dataplane V2 `NetworkPolicy` + clear-SNI egress proxy; preserve exact host/method allowlists (`403 HEAD`, deny `/admin` on operator origins) and fail-closed `access_epoch` disablement. | **1.0 – 1.5 weeks** | **Medium** |
| **5. IaC, CI/CD, Observability & Local Parity** | Terraform/Helm/Kustomize manifests, GKE Workload Identity & KMS IAM, log exclusion filters, updated rollout/smoke automation, and `kind`/`k3d` or dual-adapter local test stack. | **1.0 – 1.5 weeks** | **Medium** |
| **6. Full Live-GCP Re-Qualification** | Re-run and re-certify all 6 live GCP gates (`image_schema`, 17-case `recovery`, 4-browser `identity_handoff`, 9-case `operations_economics`, live `STORAGE-001` R2/KMS/GC, `SMOKE-01`–`05`) and rewrite [`docs/hosting/operations/`](../operations/README.md). | **1.0 – 2.0 weeks** | **High** *(mandatory for pilot safety)* |
| **Total to Reach Current Parity** | **Full production replacement** | **~7.5 – 12.5 weeks** | **High opportunity cost** |

**Schedule & product impact:** Spending 2–3 months on a lateral infrastructure rewrite directly delays admitting Pilot 0 operators, completing the 4-week repeat-use gate before GCP credits expire (**January 22, 2027**), and shipping revenue-enabling features (`SUB-004`–`009` Stripe billing, `SEC-002` multi-user workspaces, portals, and AI triage).

---

## 5. Honest Scorecard: Genuine Benefits vs. Costs

### Where Kubernetes *Genuinely Wins*

1. **Multi-node scheduling & automated node repair:** Once EPM outgrows 1–2 VMs, K8s handles bin-packing, OS patching, and draining unhealthy nodes without turning `host_agent` into a bespoke multi-host scheduler.
2. **Declarative per-operator rollouts (`H10`):** Canary cohorts and per-operator image pin updates are cleaner via declarative K8s manifests than imperative shell/Python scripts (`epm-pilot0-rollout.sh` is already ~50 KB).
3. **Standardized cloud-native security & team portability:** Workload Identity, `NetworkPolicy`, RBAC, and Helm/Kustomize are widely understood by SRE/DevOps hires, whereas EPM's custom `systemd` + `nftables` + `SO_PEERCRED` + `prjquota` stack is bespoke.
4. **Better substrate for future stateless services:** When EPM adds stateless **Tenant/Owner Portals (`PORTAL-001/002`)**, **AI triage workers**, **email ingestion (`INGEST-002`)**, and **billing webhooks (`H09`)**, K8s handles heterogeneous autoscaled workloads cleanly.
5. **Reduced host-script drift:** Declarative reconciliation eliminates ad-hoc host/script mismatches (e.g., `MANIFEST = "..."` vs `EPM_ADMIN_IMAGE_SHA`).

### Where Kubernetes *Hurts Right Now*

1. **Negative ROI at 1–2 VMs:** Introduces an entire second distributed control plane (API server, etcd, CNI, CSI, Ingress controller, RBAC, token rotation) without eliminating single-VM or single-writer SQLite failure domains.
2. **Higher cloud bill:** Breaks the `$300/month` 100-operator envelope on GKE Standard/Autopilot.
3. **Weak fit for `H11` idle suspension/wake:** 15–90s pod+PD cold wake vs. 1–3s local Docker wake.
4. **Throws away freshly qualified work:** Discards ~40k–55k LOC of verified `H02`/`H05`/`H06`/`H07`/`STORAGE-001` host plumbing before customer demand is proven.
5. **Higher 2 AM debugging burden for a lean owner:** Troubleshooting stuck `Terminating` pods or GCE PD `Multi-Attach` errors is materially heavier than `docker ps` + `journalctl` on an Ubuntu host.

---

## 6. Recommendation & Concrete Re-Evaluation Triggers

### Immediate Plan (Now → 100 Operators)

1. **Keep GCE + Docker + systemd** through Pilot 0, `H07` / `STORAGE-001` live rollout, and `H08`–`H09` (first ~50–100 operators across 1–2 VMs).
2. **Fix operational friction cheaply without K8s:** Address script/host drift (such as `epm-pilot0-rollout.sh`) by converging on a single declarative host manifest / reconciler — see the proposed [`epm-ctl` Declarative Host Reconciler Design](../../active/EPM_CTL_DECLARATIVE_HOST_RECONCILER_DESIGN.md) (4 incremental PRs, ~6–8 days rather than a months-long platform rewrite).
3. **Keep future migration cheap at zero extra cost:** Keep business modules and upcoming features (`SEC-002`, `PORTAL-001/002`, AI triage) decoupled from `SO_PEERCRED`, `prjquota`, and Docker behind clean application ports.
4. **Use Cloud Run as a lightweight stepping stone if needed:** When stateless workloads arrive (AI triage workers, public tenant/owner portals, webhook receivers), **Google Cloud Run** offers zero-ops autoscaling and pay-per-request pricing with `$0` cluster fee — avoiding Kubernetes until a unified cluster genuinely pays for itself.

### Re-Evaluate Kubernetes Only When **2+ Triggers** Are Met

| Trigger | Concrete Threshold | Why It Changes the Math |
| --- | --- | --- |
| **1. Multi-VM Scale & Revenue** | **> 2–3 host VMs (~150–250+ paid operators)** and MRR comfortably absorbs `$500–$1,000+/mo` infra | Cluster fee (`$74.40/mo`) and per-PVC overhead become negligible against revenue, and manual VM placement stops scaling. |
| **2. Custom Scheduler Creep** | `H10` / `H11` work starts forcing `host_agent` to build cross-VM placement, node draining, and fleet-wide rolling upgrades | Avoiding bespoke cluster-scheduler maintenance now saves more engineering time than K8s costs. |
| **3. Stateless Service Sprawl** | 3+ independently scaled services (portals, AI triage, email ingestion, notification/billing workers) running alongside operator runtimes | Consolidating deployment, networking, observability, and IAM under one orchestrator simplifies operations. |
| **4. Database Architecture Shift** | Migration from per-operator SQLite to shared managed Postgres (e.g., Cloud SQL / Aurora with RLS) for multi-user/portal scale | Operator pods become **100% stateless**, eliminating RWO-PVC fragmentation, 15–45s attach latency, and `Recreate`-only rollouts — making GKE (or Cloud Run) a clean fit. |
