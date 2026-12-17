# H07.4 — Pre-claim provisioning

Implemented for development on 2026-12-15. [Scope and exit criteria](automated-provisioning.md#execution-and-evidence) · [Local profile](../../../../application/deploy/hosted-mvp/local-test/README.md#provisioning-profile)

## Delivered

The controller checks the current worker lease, intent, deployment and assignment against the Admin registry. It records stage receipts in host inventory and checks observed resources again on retry. The existing Admin progress timeline follows the durable stages.

| Stage | Evidence |
| --- | --- |
| Prepare | Image digest and isolated storage. Local assignments own three labelled volumes and an internal bridge. Native assignments use the host resource plan, storage verification and scoped backup principal. |
| Initialize | Assigned workspace UUID, disabled source and policy, recovery namespace and key, validated schemas, optional pinned synthetic dataset and measured usage. Incomplete initialization requires inspection. A verified retry skips seeding. |
| Verify | Local container and gateway checks include a private assignment probe. Native checks include held source registration, running image and network, socket ownership, private health, disabled access, denied business request and gateway projection readback. |

Jobs stop at **Protect**. Recovery metadata starts with unknown protection. H07.5 must verify protection before Ready. No invitation, claim, business session or automatic onboarding is enabled here. No schema change or live deployment.

## Focused validation

- 49 passed across assignment workspace and host, provisioning worker, Admin control and HTTP, and workspace service tests. Coverage includes incomplete seed, replay, registration conflicts, incorrect business access and the protection barrier.
- 4 manual provisioning regression tests passed separately.
- 1 Docker Desktop smoke test passed with disposable empty and sample assignments. Real admission, worker, inventory, containers and gateway ran with a test transport and an isolated image built over the local development image. Both jobs reached Protect. Only the sample had properties. Both assigned hosts and a sibling-origin request returned 403. An unknown host returned 404. The test removed its temporary containers, networks and volumes.
- Ruff check and format check passed for 17 Python files. Module complexity reported zero findings. Compose profile validation and git diff checks passed.

To repeat the Docker smoke test from application/ with a dedicated Docker Desktop test daemon and built local image, run

```bash
EPM_LOCAL_IMAGE_ID=epm-local-hosting-test:dev PYTHONPATH=apps/server:deploy/hosted-mvp/local-test \
  .venv/bin/python -m pytest -q apps/server/app/modules/host_agent/tests/provision_smoke.py
```

## Qualification boundary

Hosted tests used real registry and inventory stores with simulated native services. Protected registration file replay and the HTTP denial check were tested separately. Production service composition, installed deployment configuration and TLS material, live quota, backup proxy, relay and gateway qualification remain unverified. Keep automatic creation disabled pending integration and rollout qualification. The local denial server covers only the pre-claim phase. The Docker check did not exercise a full Compose restart or browser sign-in.
