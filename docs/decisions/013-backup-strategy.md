# ADR-013: Backup Strategy

## Status

Accepted. The local Velero target is replaced by Garage; see [ADR-025](025-garage-velero-local-backups.md).

## Context

The cluster needs a backup strategy that protects against accidental deletion, data corruption, and site-level disaster. Backups must cover three distinct layers: Kubernetes resource manifests, persistent volume data, and the etcd database. The 3-2-1 rule requires at least three copies on two media types with one offsite.

These layers require two separate backup mechanisms. Velero operates at the Kubernetes API layer. It can back up manifests and PVC data, but it requires a running API server and cannot snapshot etcd. An etcd snapshot can bootstrap a cluster from nothing but knows nothing about application data. Every major Kubernetes distribution (OpenShift, Rancher, RKE2, Gardener) maintains separate pipelines for these two concerns. On a single control-plane kubeadm cluster, etcd corruption without a snapshot means a full cluster rebuild.

## Decision

Two backup pipelines, both storing data locally on the NAS for fast recovery and offsite in AWS S3 for disaster recovery:

**Velero** handles application-layer backups. It uses the AWS plugin for S3-compatible storage, Kopia for file-system PVC backup, and two storage targets: standalone MinIO on an NFS-backed PVC for local backups, and an S3 bucket (`velero-offsite-homelab`) in us-east-1 for offsite copies. Schedules run daily for stateful namespaces (7-day retention), weekly for broader cluster resources (30-day retention), and daily offsite (30-day retention). The offsite BSL uses a `velero/` prefix separate from `etcd-snapshots/`.

**A CronJob** handles etcd snapshots. It runs `etcdctl snapshot save` daily at 02:00 UTC on the control plane node, stores snapshots on an NFS-backed PVC with 7-snapshot retention, and uploads each snapshot to the same S3 bucket under an `etcd-snapshots/` prefix.

Application backup Jobs export configuration from Proxmox disks through SQLite backups or supported native archives onto NFS. Holder Deployments keep those NFS volumes mounted for Velero's file-system backup. Prometheus TSDB is excluded because its metrics history is diagnostic and can be recreated.

## Alternatives Considered

- **NFS snapshots only**: Covers data but not Kubernetes resource state (Secrets, ConfigMaps, RBAC). Restoration requires manual re-creation of all cluster resources.
- **Restic/Kopia standalone**: Can back up PVC data but doesn't handle Kubernetes resource backup or integrate with `kubectl`-style restore workflows.
- **Backblaze B2**: Another offsite object-store option, but adds a vendor dependency. AWS was chosen because the account and IAM infrastructure already exist for Vault KMS auto-unseal.
- **Longhorn/Rook volume snapshots**: Require distributed storage (see ADR-006). Not applicable with NFS.
- **Kasten K10**: Can orchestrate both Velero-style and etcd backups via Kanister blueprints. Heavyweight and commercial, which is overkill for a homelab.
- **Velero for etcd**: Not possible. Velero requires a running API server and cannot snapshot or restore etcd. Confirmed by upstream maintainers.
- **adfinis/kubernetes-etcd-backup Helm chart**: Handles snapshot scheduling and local retention but does not support offsite upload. A custom CronJob provides the same functionality with S3 upload included.

## Rationale

- **Two pipelines by design**: etcd snapshots solve "the cluster is dead" scenarios; Velero solves "I deleted a namespace" scenarios. These are fundamentally different recovery paths that cannot be unified without fragility.
- **Every layer local + offsite**: Both Velero and etcd snapshots land on the NAS (fast restore) and S3 (disaster recovery). Consistent storage strategy across both pipelines.
- **In-cluster S3 via MinIO**: Provides S3-compatible storage without cloud dependency. Velero's AWS plugin works unmodified against MinIO. An NFS-backed PVC with Retain policy preserves data on an intact NAS, but a rebuild must deliberately reconnect the original backup directory.
- **Resource + volume data**: Velero backs up Kubernetes manifests and `nfs-client` PVC data via Kopia file-system backup. A volume policy skips the Proxmox disks, whose live databases a file copy cannot capture consistently, so their data is outside this pipeline ([ADR-040](040-proxmox-csi-volumes.md)).
- **Three Velero schedules**: Daily backups for stateful namespaces catch frequent changes. The weekly full-cluster backup provides broader on-site coverage, and the daily offsite backup keeps a month of copies that survive losing the NAS.
- **AWS S3 Standard-IA lifecycle**: Objects transition from S3 Standard to Standard-IA after 30 days. Noncurrent versions expire after 90 days, limiting retained object versions and storage costs.
- **Selective restore**: Velero supports namespace-scoped and resource-scoped restores, allowing targeted recovery without affecting the rest of the cluster.
- **Reuse existing AWS account**: The account, IAM patterns, and Terraform module already exist for Vault KMS auto-unseal. Adding an S3 bucket and IAM user follows the same pattern.

## Consequences

- Two backup mechanisms to operate and monitor. PrometheusRules alert on both Velero schedule failures and etcd snapshot staleness.
- Offsite backups add a runtime dependency on AWS S3 availability and internet egress. Cilium network policy allows HTTPS egress (0.0.0.0/0:443) from the backups namespace.
- AWS credentials are stored in Vault and synced via ExternalSecret. During a DR rebuild where Vault is not yet available, credentials must be manually created from a password manager.
- Velero restore may conflict with Argo CD's desired state. Argo CD sync should be verified after any restore.
- The `vault-aws-kms` Secret is not backed up by Velero and must be manually created before Vault can start during disaster recovery.
- Backup coverage for Proxmox disks depends on each application's export process. Restore drills must cover both database contents and required configuration files; a database export alone does not capture the entire PVC.
- The etcd-backup CronJob requires `hostPath` access to `/etc/kubernetes/pki/` and connects to etcd via the node IP (downward API).
- The CronJob backs up the full control plane PKI alongside each etcd snapshot. Both are required for disaster recovery on a replacement node.
