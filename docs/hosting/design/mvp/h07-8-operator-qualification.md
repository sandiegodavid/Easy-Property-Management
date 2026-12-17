# H07.8 Operator release review · December 17, 2026 UTC

**Prepared for review. Dispatch blocked.** Scope is one synthetic Operator on candidate instance 5946111602763725039 under epmdemo.xyz. No Pilot 0, live email, automatic admission or rollout approval. The [checkpoint](h07-8-checkpoint.md) records the earlier host checks.

[Draft compatibility manifest](h07-8-operator-compatibility.json) SHA-256 `6c64b1080910acd3cd1c7ca70fc75622214cf6e813f250ab1878544a7e45de52`. The release UUID is proposed only. The artifact reference is a catalog label. Use the immutable Docker reference below for inspection. No release row or protected pass reference was created.

## Installed evidence

| Observation | Result |
|---|---|
| Docker image inspect | Linux amd64. The local image ID and Docker RepoDigest both yielded `epm-h078-operator@sha256:698f1df1deef263918dfbc9cbf0fb293cb2f81a247531f93c6ff4a51cbcf50cd` (ID is the digest portion). No external registry lookup. Entrypoint uses app.modules.hosted_access.infrastructure.operator_entry. |
| Operator installation | inspect('operator') validated 796 package and resource files against hosted-candidate.json. Installed and staged inventory SHA-256 `4a9bd3acce3de477a369cc733babac23c6d679f0381931e1fbaa173ed21575c8`. All three schema resources implemented. Acceptance infrastructure_candidate, runtime unavailable. |
| Operator inputs from installed inventory | Source `964765de3dfd5dc5ea03d5162528f2e643844bc9e81f85f8684d57c47f6a70bf`, wheel `917f42c66433c64c182f83c0eeb624d23b46e6ea39ba72da5b5a6b1a501b47b3`, dependency lock `f412c378238462c445be5af708b4db23d4fa734dee72b768bb62d3433aeb23bc`. |
| Host inventory read-only | host_identity.agent_contract_version and alembic_version matched the manifest. Inventory remains agent-owned. |
| Admin peer | inspect('admin') passed on `21b5069c035d2c5f08fad64e551dbe304c47538baeb2f8c55a745dee1671db00`. File hashes matched Operator for application source_contracts, identity_states and handoff_channel, infrastructure handoff_channel and handoff_signing, and platform hosted_contracts compatibility. The source reference pins source_contracts.py. |
| Contract checks | 17 focused test_hosted_ports.py cases passed with selection `manifest or compat or artifact or qualification`. CompatibilityManifest parsed the draft. require_compatible rejected unavailable evidence with an otherwise matching synthetic assignment and runtime. |

### API comparison

Ran the repository export_openapi.py export function against the installed Operator twice with no network, no workspace and temporary scratch space. The composed API hash in the manifest was stable. This checks the exported schema only. The checkout snapshot SHA-256 was `ef20ec3cfeb14a2f02d42873d4caf4888d37e5f455096aacf40635f49f4e6267`. Image FastAPI/Pydantic versions were 0.168.1/2.14.4 and local versions were 0.143.0/2.14.0.

A recursive comparison found only three added `format: binary` annotations in the image under components.schemas, on Body_uploadFile.properties.file, Body_importIntakeSource.properties.files.items and Body_attachConditionEvidence.properties.file. All paths, 741 schema names, property names and required lists matched. Keep the installed digest. Check actual multipart requests against the packaged client before claiming upload interoperability.

## Review and remaining proof

1. Reviewer should check the image, peer pins, three upload differences and synthetic scope. Record reviewer and decision in protected qualification evidence. Reject changed inputs and regenerate the packet if any pin changes.
2. Native qualification remains unavailable. The prior six-actor measurement, isolated store checks and current inventory checks do not prove serving readiness. Exercise the exact release with isolated protected stores, restore, socket and relay checks and current retained-quota accounting. Do not treat a five-second capacity snapshot as durable evidence of admission.
3. Provider qualification remains unavailable. The prior Google-only check and Admin MFA did not create an Operator session. Use the approved isolated rehearsal boundary and the designated Operator account for the real handoff. Obtain session evidence and immediately run hosted SMOKE-01 through SMOKE-05 at deployment. Stop on failure. If the rehearsal requires an already-qualified catalog entry, keep registration closed and use an isolated qualification harness first.
4. Only after both proofs pass, bind separate protected evidence references to this digest, revalidate against actual assignment and runtime, recompute the manifest hash and review before immutable registration. No user attestation substitutes for a missing test.
