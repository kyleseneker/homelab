# Velero

Velero backs up and restores Kubernetes resources and persistent volume data ([ADR-013](../decisions/013-backup-strategy.md)).

## Details

| Field | Value |
|-------|-------|
| Chart | `velero` |
| Repository | <https://velero-io.github.io/helm-chart> |
| Version | 12.2.6 |
| Server | `velero/velero:v1.18.5`, pinned in values because the chart's default trails releases |
| AWS plugin | `velero/velero-plugin-for-aws:v1.14.5`; Renovate updates it together with the server |
| Namespace | `backups` (CreateNamespace=true) |

## Key Configuration

### Backup Storage Locations

| Setting | `local` (default) | `offsite` |
|---------|-------------------|-----------|
| Store | [Garage](garage.md) at `http://garage.garage.svc.cluster.local:3900`, path-style | AWS S3 |
| Bucket | `velero` | `velero-offsite-homelab`, under the `velero` prefix |
| Region | `garage` | `us-east-1` |
| Credentials | ExternalSecret `velero-local-credentials`, from Vault `infrastructure/garage` | ExternalSecret `velero-offsite-credentials`, from Vault `infrastructure/velero-offsite` |

The offsite bucket also holds the [etcd backup](etcd-backup.md) and the [Vault snapshots](vault.md#backup) at its top level, which is why the offsite location needs its prefix. Terraform in `terraform/aws` manages the bucket. It is versioned, its objects move to Standard-IA after 30 days, noncurrent versions expire after 90 days, and objects under `vault-raft-snapshots/` expire after 30 days. No volume snapshot location is configured.

### Volume Backup

- **Default method**: File system backup through Kopia (`defaultVolumesToFsBackup: true`)
- **Node agent**: A DaemonSet on every node, the control plane included, copies volume data at the file-system level
- **Volume policy**: The `velero-volume-policy` ConfigMap skips volumes in the `proxmox-lvm` class, whose databases and TSDB a file copy cannot capture consistently ([ADR-040](../decisions/040-proxmox-csi-volumes.md)). Every schedule and `make k8s-backup` use it.

### Backup Schedules

| Schedule | Cron | Scope | TTL |
|----------|------|-------|-----|
| `daily-stateful` | 03:00 UTC daily | `media`, `monitoring`, `auth`, `home-automation` namespaces to `local` | 7 days |
| `weekly-full-cluster` | 04:00 UTC Sunday | All except `kube-system`, `kube-public`, `nfs-provisioner`, `backups`, `garage` and `restore-sandbox`, to `local` | 30 days |
| `weekly-offsite` | 05:00 UTC Sunday | `media`, `monitoring`, `auth`, `home-automation`, `argocd`, `vault`, `external-secrets` to `offsite` | 30 days |

### Resources

| Component | CPU Request | Memory Request | Memory Limit |
|-----------|-------------|----------------|--------------|
| Server | 100m | 128Mi | 512Mi |
| Node Agent | 100m | 128Mi | 1Gi |

## Cluster Integration

Velero depends on Garage for its default backup storage location:

1. The Velero server creates a backup on each schedule.
2. It serializes the Kubernetes resources into the location's bucket.
3. The node agent copies PersistentVolume data with Kopia into the same location.
4. Garage keeps its object data on NFS.

!!! warning "Restore prerequisites"
    Recovery credentials must be available outside Vault. An offsite-only bootstrap does not need a working Garage or ESO. KMS auto-unseal needs existing Vault data and does not recreate it. Follow the staged [disaster recovery procedure](../runbooks/disaster-recovery.md#complete-cluster-rebuild), and do not start ordinary workloads until their data is restored.

File-system backup cannot capture local-path or hostPath data. SQLite and native dumps on volumes that holder pods keep mounted cover part of that gap ([Local-Path Provisioner](local-path-provisioner.md)). Live databases on NFS still need application-consistent dumps. The [restore test](restore-test.md) restores every backup volume each night. See [Backup Architecture](../architecture/backups.md). The Velero alerts are listed in [Alerting](alerting.md#backup-health).

## Upstream Documentation

<https://velero.io>
