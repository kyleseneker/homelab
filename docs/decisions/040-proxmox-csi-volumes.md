# ADR-040: Serve Node-Local Volumes as Proxmox Disks

## Status

Accepted

## Context

[ADR-006](006-nfs-local-path-storage.md) puts SQLite databases, Prometheus's TSDB, Vault's Raft storage, Garage's metadata, Loki's write-ahead log and Alertmanager's silences on `local-path` volumes, because they need a local filesystem and NFS cannot provide one. The provisioner keeps each volume as a directory on the worker VM's own disk, which ties fifteen claims to the nodes that created them:

- A drained or rebooting worker takes its stateful applications down until it is back. A VM restart keeps Home Assistant, the media applications, Prometheus, Vault and Garage down for four to five minutes, and kured's reboots after patching ([ADR-032](032-os-patching.md)) do the same overnight.
- A worker VM cannot be rebuilt or replaced without moving its volumes by hand. Deleting the VM deletes the data, so a fresh node join or an image rebuild means restoring those applications from backups.
- Claim sizes are not enforced, and the kubelet reports the whole node disk as each volume's usage. A growing volume shows up only as node disk pressure, and Prometheus's data shares the worker disk with the container images.
- The scheduler cannot place stateful pods. Each stays on the node where its volume was created.

Every cluster VM runs on one Proxmox host, and the host's LVM-thin pool holds all of their disks. A disk in that pool can be attached to any of those VMs.

## Decision

- **Driver**: Provision these volumes with the [Proxmox CSI plugin](https://github.com/sergelogvinov/proxmox-csi-plugin). Each claim becomes a disk in the host's thin pool, attached as a SCSI disk with its own filesystem to the node that runs the pod. A drained pod starts on another node and its disk follows it.
- **Scope**: Every `local-path` claim moves, Jellyfin's and Tdarr's included. Those two stay on the node with the iGPU but gain storage that outlives the node. `nfs-client` and the static media volume are unchanged: the NAS remains the storage for shared data, media and backups.
- **StorageClass**: One class with `WaitForFirstConsumer` binding, a Retain reclaim policy, ext4 and volume expansion.
- **Topology**: Each node's kubelet sets the `topology.kubernetes.io/region` and `topology.kubernetes.io/zone` labels, configured by Ansible. All nodes share one zone, the Proxmox host.
- **Proxmox access**: Ansible creates a dedicated Proxmox user and token with a role holding only the disk privileges the driver needs (`VM.Audit`, `VM.Config.Disk`, `Datastore.Allocate`, `Datastore.AllocateSpace`, `Datastore.Audit`). The ACL covers a Proxmox pool that holds the cluster's node VMs and the thin pool's storage, not `/`. The token lives in Vault and reaches the controller through an ExternalSecret ([ADR-007](007-vault-eso-secrets.md)). The controller reaches the API as `proxmox.home.seneker.io` and verifies its Let's Encrypt certificate ([ADR-030](030-public-domain-and-certificates.md)) with its image's system roots.
- **Network**: The controller runs on the control-plane node. A host firewall rule admits that node to the Proxmox API port ([ADR-016](016-vlan-segmentation.md)), and a Cilium policy lets only the controller's pods reach it.
- **Admission**: The node plugin needs privileged containers and host paths to format and mount disks. A Kyverno exception scoped to its pods covers them, like the other infrastructure exceptions ([ADR-014](014-kyverno-policy-engine.md)).
- **Terraform**: The VM module ignores changes to VM disks, since the driver attaches and detaches disks outside Terraform. Without that, an apply would detach every volume.
- **Backups**: Unchanged. The volumes stay out of Velero's file-system backup, and the application exports onto `nfs-client` volumes remain the backup ([ADR-013](013-backup-strategy.md)), because a file copy of a live SQLite database or TSDB is not consistent.
- **Drills**: The drill fence keeps the Proxmox API out of reach ([ADR-037](037-disposable-recovery-drills.md)). The drill overlay leaves the driver out and serves the StorageClass name from `local-path`, a change the fence forces.
- **Migration**: One application at a time. Stop it, copy its data onto a driver volume, rebind its claim to that volume, start it and check it before moving on. Vault takes a Raft snapshot first, and Prometheus keeps its history. The local-path provisioner leaves production once no claim uses it.

## Alternatives Considered

- **Keep `local-path`**: No new component and no Proxmox credential in the cluster. Nodes stay pets, every worker reboot is an outage for that node's stateful applications, and sizes stay unenforced.
- **Longhorn**: Replicated block storage inside the cluster. On one host every replica sits on the same NVMe disk, so replication buys mobility, not durability, for an engine and replica processes on every node and synchronous write overhead. Worth revisiting with more hosts.
- **Ceph**: Proxmox's built-in Ceph with ceph-csi is the standard production storage for Proxmox, but it needs at least three hosts with their own disks for quorum and redundancy. On one host it imitates that design while using several GiB of memory.
- **Block storage from the NAS (iSCSI)**: Would keep this data on the NAS, but the UNAS line serves only file shares.
- **NFS for these volumes**: SQLite's WAL mode and the TSDB need a local filesystem (ADR-006).
- **OpenEBS LVM LocalPV or TopoLVM**: Real, sized volumes from an LVM group inside each node, but still node-local, so pods stay pinned.
- **Proxmox cloud controller manager**: Would set the topology labels and provider IDs itself, but adds a second privileged component and token for labels that never change on one host.
- **Granting the token on `/`**, as the upstream install guide does: simpler, but lets a compromised cluster change every VM on the host.

## Rationale

- **Production pattern**: Virtualized and cloud clusters attach hypervisor-managed disks through a CSI driver, as vSphere's driver and cloud block volumes do, with volumes bound to a zone. Here the Proxmox host is the zone.
- **Disposable nodes**: Data outlives the node VM, so a node can be drained, rebuilt or replaced without moving data by hand. The upgrade and node-join work in [Phase 2.1](../roadmap/phase-2-kubernetes-hardening.md#21-upgrade-the-unsupported-platform) depends on that.
- **Shorter disruption**: A drain or reboot restarts stateful applications on another node in about a minute instead of waiting for the node.
- **Real capacity**: Sizes are enforced, per-volume usage reaches Prometheus, and a volume grows by editing its claim.
- **No outside dependency**: The driver runs in the cluster and talks only to the local Proxmox host.

## Consequences

- The cluster holds a Proxmox credential. Its ACL is the security boundary, because the driver does not check which disks belong to the cluster. Proxmox grants storage rights per storage entry, so the token reaches every volume in the thin pool, the template's and the drill VMs' disks included. A separate thin pool would need space the volume group does not have.
- The control-plane node depends on the Proxmox API. If the API or the controller is down, or the API's certificate has expired, running pods keep their disks, but nothing can create, attach or detach a volume, so drained pods wait.
- Volumes belong to the host. With a [second Proxmox host](../roadmap/phase-4-compute-and-storage.md#41-add-a-second-compute-host), a volume reaches only VMs on its own host, and moving it is an offline migration.
- The data is still one copy on one NVMe disk. A host or disk failure means restoring from the NAS and offsite backups, as it does now.
- Jellyfin and Tdarr stay tied to the node with the iGPU.
- Terraform stops managing VM disks after creation, so resizing a node's boot disk is a separate, deliberate step.
- The driver is a community project with one main maintainer. A regression could stop volumes attaching anywhere in the cluster, so upgrades go through Renovate and the upgrade drill like other platform components.
- Each application stops once, briefly, during the migration.
- Drills use `local-path` in place of the driver, so they do not exercise volume attachment.
- The node plugin's Kyverno exception and the host firewall rule add standing exceptions to the cluster's baseline.
