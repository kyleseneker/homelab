# ADR-037: Run Recovery Drills on Disposable Clusters Built from Production's Definition

## Status

Accepted

## Context

Recovery is tested at two levels, which Azure's Well-Architected guidance keeps separate: component restores and full drills ([RE:09](https://learn.microsoft.com/en-us/azure/well-architected/reliability/disaster-recovery)). [ADR-034](034-restore-testing.md) automates the first level. Production restores every backed-up application, each etcd snapshot and the Vault snapshot into a fenced sandbox on a schedule and checks the result. Those tests run inside the cluster they would help recover, so they cannot cover the cluster being gone:

- building machines, `kubeadm init`, Cilium and the Argo CD bootstrap
- a control plane recovered from an etcd snapshot with the backed-up PKI and configuration
- decrypting that snapshot's Secrets through the KMS plugin ([ADR-036](036-etcd-secret-encryption.md))
- rehearsing platform upgrades before production takes them

A restore lab of two VMs, built by Terraform from a Packer template on an isolated bridge, can cover those. Run as a standing cluster, such a lab goes wrong in four ways:

- It stays up between drills and drifts from production. It carries its own application definitions, a fraction of production's, and fails on version mismatches production never has.
- Its control-plane drills become scripts written for the lab. They pin the component versions they were verified with and break when later releases remove the etcd tooling they call, and nothing notices because nothing runs them between drills. They test themselves rather than the runbook a real recovery would follow.
- A network boundary that blocks private networks but allows the public internet makes the scripts keep recovered workloads from running, because a restored production etcd holds working credentials, webhooks and jobs aimed at production's public endpoints, such as the offsite backup bucket.
- Running it pushes the single Proxmox host past 90% memory.

AWS treats configuration drift at the recovery site as an anti-pattern and expects the recovery environment to come from the same templates as production ([REL13-BP04](https://docs.aws.amazon.com/wellarchitected/latest/framework/rel_planning_for_recovery_config_drift.html)). The research behind ADR-034 puts full rebuild drills at quarterly to annually, and after platform changes. [CNCF guidance](https://www.cncf.io/blog/2026/09/10/kubernetes-disaster-recovery-guidance-from-three-reproducible-failure-scenarios/) adds that a real test restores into a clean target that has never run the application.

## Decision

Run no standing recovery lab. Each recovery drill builds a fresh cluster from production's own definition inside a fenced network, recovers into it from the offsite copies by the runbooks, records the result and destroys the cluster.

### Cluster

- The drill cluster uses production's Packer template build, Terraform module, Ansible roles and Argo CD ApplicationSet. Drill machines carry production's hostnames and addresses beside their fence addresses, so restored certificates and manifests work unchanged. A drill overlay changes only what the fence forces: the proxy for the clients that use it, the offsite location and its credentials, and VM sizes.
- What production reaches outside the cluster has stand-ins inside the fence at production's addresses. A site machine serves the NAS's NFS share, DNS for production's names and the offsite bucket, and a node advertises the iGPU that production passes through. The stand-ins start empty, so the drill recovers into storage that never held production's data.
- Between drills only the host's bridge and firewall, the Terraform workspace, the provisioning identity and the drill credentials kept outside the repository remain. The VMs exist only while a drill runs.

### Boundary

- Drill machines have no route off the bridge, and the host does not route at all. Services on the Proxmox host are their only way out: a read-only pull-through cache for container images, a forward proxy that allows only listed hosts, and time.
- The proxy's list holds the regional AWS KMS endpoint and the read-only sources a build fetches from: the Git repository, package and chart repositories, and release downloads. Nothing that production's workloads write to is on it. KMS is needed for the Vault seal key and the etcd encryption key, and their credentials can only encrypt and decrypt with those keys.
- Only the clients the overlay points at the proxy use it: the node build, Argo CD, Vault and the KMS plugin. Recovered workloads are not among them.
- Offsite backups are copied from S3 onto the stand-in bucket with read-only credentials before any restore begins. The drill still recovers from the offsite copy alone, and the production bucket is never reachable from inside.
- Because the fence sits at the host and does not depend on the cluster's own state, it holds after an etcd restore replaces that state with production's. Recovered workloads run normally inside it, and no drill needs a quarantine step.

### Drills

- **Rebuild**: build the cluster, restore Vault and the Velero backups, and run the ADR-034 checks against the result. Then restore one application in place by the runbook, which is the restore most likely to happen for real.
- **Control plane**: give a fresh machine production's control-plane identity inside the fence and follow the disaster recovery runbook's etcd restore, with the KMS plugin, its image and its credentials. Pass when Secrets read back through the recovered API.
- **Upgrade rehearsal**: build the cluster at production's version and take the next minor version on it before production does.

Drills run quarterly, and after a Kubernetes minor upgrade, a major upgrade of etcd, Cilium, Velero or Argo CD, or a change to backup formats or storage. A drill that finds a runbook step wrong fixes the runbook before it counts as passed. The [recovery drills runbook](../runbooks/recovery-drills.md) holds the procedures.

### Evidence

At the end of each drill the operator pushes its outcome and the elapsed time of each phase to the Pushgateway. The phase times are the RTO evidence ADR-034 leaves to drills. An alert fires when no drill of a kind has passed in 100 days.

## Alternatives Considered

- **A standing lab with refreshed scripts**: Fixes broken scripts for a while, but drift and script rot return, and the scripts still test themselves rather than the runbook.
- **A permanent staging cluster**: One Proxmox host has no room for it. Revisit with the second host ([Phase 6](../roadmap/phase-6-platform-engineering.md)). Even then, drills should build fresh: a standing environment drifts in exactly the way a drill exists to catch.
- **Drill in production**: An in-place etcd restore on production proves the real thing, at the cost of an outage and the risk of a failed drill becoming an incident. AWS lists production failover exercises as an anti-pattern.
- **Boot an API server in the nightly etcd test**: Daily evidence instead of quarterly, but the job would need the cluster CA keys and the KMS decrypt capability. A scheduled production job with a standing path to every Secret is the exposure ADR-036 removed.
- **Drill addresses throughout**: Gives the drill its own network identity, but every manifest that names an address, from the Gateway and its pool to the NFS volumes and network policies, would need an overlay patch. Applications generated from one ApplicationSet cannot take per-application patches without a second definition of each application, and a real rebuild returns to production's addresses anyway.
- **Mirror every source on the host**: A complete air gap, but every chart, package and Git source in production's definition would have to point at the mirrors instead, which is the drift this decision removes.
- **Keep the internet-facing boundary and quarantine recovered workloads**: Works only while every drill remembers to quarantine every object type that can reach out, and a drill whose workloads never run proves less.

## Rationale

- **Drift has nowhere to hide**: A cluster built from production's definition fails a drill where production would fail a rebuild. A standing lab hides that failure behind its own definitions.
- **The runbook is what gets tested**: Drills follow the documents a real recovery uses, so fixing a failed drill fixes the recovery.
- **The fence does not depend on what was restored**: A host-level boundary keeps production's credentials contained whatever state the drill recovers, which lets recovered workloads run and be checked.
- **Lapses are visible**: A drill that stops happening raises an alert instead of rotting quietly.
- **Capacity is used only when needed**: The host carries the drill VMs for the length of a drill, not between them.

## Consequences

- Each drill takes longer, since building the cluster is part of it. That build time is measured, and it is part of any real rebuild's RTO.
- The registry cache and the forward proxy are host services to maintain, used only during drills. The proxy's list has to follow production's sources, so CI fails when a chart repository or download is missing from it.
- Upgrade rehearsals start from production's version each time, instead of from a standing cluster that may already be ahead of production.
- The control-plane drill proves ADR-036's recovery path: a production snapshot's encrypted Secrets decrypt on a replaced node. The rebuild drill exercises `kubeadm init` with encryption enabled.
- Stand-ins cover what the cluster needs from the NAS, the gateway and S3, not those systems themselves. Losing one of them is tested by its own runbook, not by a drill.
- Drills still share the Proxmox host's failure domain, so losing the host is not tested. That needs a drill onto other compute.
