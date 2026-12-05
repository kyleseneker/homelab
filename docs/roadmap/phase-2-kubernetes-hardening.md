# Phase 2 — Kubernetes Hardening

**Status:** In progress. Enforce-mode Kyverno policies, selected Cilium policies, resource limits and operational alerts already exist.

**Goal:** Run a supported and maintainable cluster with explicit access and capacity boundaries. Addresses K2, K3, K9, K11, K15, K34 and K42–K49 in the [assessment](assessment.md).

## 2.1 Upgrade the unsupported platform

Production and shared image defaults use Kubernetes 1.35.10. The lab runs 1.36.5; the [current inventory and rehearsal results](../runbooks/upgrading-kubernetes.md#current-platform-and-verified-rehearsal) record its limits. Kubernetes 1.35 reaches end of life on 2027-02-28. A version-string change does not upgrade existing nodes. Follow the [staged upgrade runbook](../runbooks/upgrading-kubernetes.md) and the [upstream release status](https://kubernetes.io/releases/).

- [ ] Select a supported destination and verify the complete compatibility matrix against primary release documentation.
- [ ] Rehearse the remaining minor upgrades, starting with 1.36 → 1.37, with an isolated restore and a rollback/rebuild path.
- [ ] Upgrade one minor at a time; retain and test compatible etcd backup/restore tooling.
- [ ] Update Packer, Ansible, CLI pins, schema target and runbooks together. Demonstrate both an upgrade and a fresh node join.

## 2.2 Make least privilege real

- [ ] Deploy the audit/Alloy fixes and confirm secret and token payloads no longer enter new logs. Assess access to retained historical logs separately.
- [ ] Exercise each Kyverno rule with violating regular and init containers, plus legitimate privileged infrastructure exceptions.
- [ ] Replace blanket namespace exceptions incrementally where workloads actually conform; do not enable enforcement by breaking essential controllers.
- [ ] Measure egress and management reachability before tightening policies in working namespaces.
- [ ] Inventory provisioning API-token permissions, endpoint TLS trust and floating tool/runtime versions; reduce broad credentials and replace trust bypasses with configured CA trust.
- [ ] Verify Secret rotation updates dependent workloads, including reloads or restarts where required.
- [ ] Encrypt Secrets at rest in etcd with a KMS provider whose key lives outside the cluster. Every etcd snapshot, the offsite copy included, holds Secrets in plain form, among them bootstrap credentials that never pass through Vault. A key kept on the control-plane node would land in the control-plane archive beside the snapshot. Rewrite existing Secrets afterwards and rehearse an etcd restore with the provider in place.
- [ ] Evaluate an image registry allowlist after enumerating the current image sources. A permitted registry is not proof of trustworthy provenance.

## 2.3 Budget resources and maintenance

- [ ] Use at least a representative workload cycle of VPA/Prometheus and OOM history to set namespace budgets.
- [ ] Add measured ResourceQuotas and selected LimitRanges with room for upgrade surge, Jobs and recovery. Avoid arbitrary limits on all system namespaces.
- [ ] Add root-disk headroom and local-path directory visibility; PVC capacity declarations do not enforce a directory quota.
- [ ] Document singleton `minAvailable:1` PDB handling for a planned drain. It can block eviction but cannot keep a failed singleton available.
- [ ] Apply topology spread to multi-replica stateless services when placement can improve availability. Respect node affinity and local storage.
- [ ] Verify certificate readiness, expiry and missing metrics alerts independently.

## Definition of Done

The cluster is on a supported, tested version combination; denied operations are proven; a worker can be drained and returned with a documented downtime expectation; capacity alerts correspond to actual storage and memory constraints.
