# Phase 2 — Kubernetes Hardening

**Status:** In progress. Enforce-mode Kyverno policies, default-deny Cilium policies, resource limits and operational alerts already exist.

**Goal:** Run a supported and maintainable cluster with explicit access and capacity boundaries. Addresses K2, K3, K9, K11, K15, K34 and K42–K49 in the [assessment](assessment.md).

## 2.1 Upgrade the unsupported platform

Production and shared image defaults use Kubernetes 1.35.10, which reaches end of life on 2027-02-28. A version-string change does not upgrade existing nodes. Follow the [staged upgrade runbook](../runbooks/upgrading-kubernetes.md) and the [upstream release status](https://kubernetes.io/releases/).

The next step is 1.35 → 1.36, which Cilium 1.20 already supports. Production's Kyverno 1.19 supports Kubernetes only through 1.35. Kyverno 1.20.0 tests 1.34 through 1.37 but denies every controller a PolicyException covers ([kyverno#18675](https://github.com/kyverno/kyverno/issues/18675)). The step waits for 1.20.1, whose fix the [regression tests](../infrastructure/kyverno.md#local-regression-checks) pass on the release branch.

- [ ] Select a supported destination and verify the complete compatibility matrix against primary release documentation.
- [ ] Rehearse each minor upgrade on an [ADR-037](../decisions/037-disposable-recovery-drills.md) upgrade drill built at production's version, starting with 1.35 → 1.36, with a rollback or rebuild path.
- [ ] Upgrade one minor at a time; retain and test compatible etcd backup/restore tooling.
- [ ] Update Packer, Ansible, CLI pins, schema target and runbooks together. Demonstrate both an upgrade and a fresh node join.

## 2.2 Make least privilege real

- [ ] Exercise each Kyverno rule with violating regular and init containers, plus legitimate privileged infrastructure exceptions.
- [ ] Replace blanket namespace exceptions incrementally where workloads actually conform; do not enable enforcement by breaking essential controllers.
- [ ] Inventory provisioning API-token permissions, endpoint TLS trust and floating tool/runtime versions; reduce broad credentials and replace trust bypasses with configured CA trust.
- [ ] Verify Secret rotation updates dependent workloads, including reloads or restarts where required.
- [ ] Prove Secret encryption in a rebuild ([ADR-036](../decisions/036-etcd-secret-encryption.md)). The first rebuild drill passes `kubeadm init` with encryption enabled.
- [ ] Evaluate an image registry allowlist after enumerating the current image sources. A permitted registry is not proof of trustworthy provenance.

## 2.3 Budget resources and maintenance

- [ ] Use at least a representative workload cycle of VPA/Prometheus and OOM history to set namespace budgets.
- [ ] Add measured ResourceQuotas and selected LimitRanges with room for upgrade surge, Jobs and recovery. Avoid arbitrary limits on all system namespaces.
- [ ] Apply topology spread to multi-replica stateless services when placement can improve availability. Respect node affinity and local storage.
- [ ] Verify certificate readiness, expiry and missing metrics alerts independently.

## 2.4 Watch object storage use

Garage runs as shared object storage in its own namespace ([ADR-039](../decisions/039-shared-object-storage.md)), but nothing yet shows how full each bucket is.

- [ ] Add a usage job with an admin token scoped to bucket reads. Push each bucket's size and quota to the Pushgateway, and alert when a bucket passes 80% of its quota.

## 2.5 Move node-local volumes to Proxmox disks

Fifteen `local-path` claims keep their data inside a worker VM's disk, so they cannot leave that node, are down while it restarts, and have no enforced size. [ADR-040](../decisions/040-proxmox-csi-volumes.md) moves them to Proxmox disks through the Proxmox CSI plugin.

- [ ] Create the Proxmox pool, role, user and token with Ansible, scoped to the node VMs and the thin pool, and store the token in Vault.
- [ ] Set the kubelet's region and zone labels, make the VM module ignore disk changes, and admit the control-plane node to the Proxmox API in the host firewall.
- [ ] Deploy the plugin with its StorageClass, CA trust, network policy and Kyverno exception. Prove create, attach, detach, expansion and a node drain with a test claim.
- [ ] Give the drill overlay a `local-path` stand-in for the StorageClass and leave the plugin out.
- [ ] Migrate the claims one application at a time, Vault last after a Raft snapshot. Keep the new volumes out of Velero's file-system backup and confirm the restore tests still pass.
- [ ] Alert on per-volume usage.
- [ ] Remove the local-path provisioner from production. Update ADR-006's and ADR-039's consequences, the storage docs, assessment K42 and the Phase 8 Jellyfin item.

## Definition of Done

The cluster is on a supported, tested version combination; denied operations are proven; a worker can be drained and returned with a documented downtime expectation; capacity alerts correspond to actual storage and memory constraints.
