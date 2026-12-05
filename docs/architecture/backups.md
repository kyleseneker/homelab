# Backups

This document covers the backup architecture: Velero to Garage on-site ([ADR-025](../decisions/025-garage-velero-local-backups.md)), Velero to AWS S3 offsite, and a separate etcd snapshot CronJob.

## Backup Architecture

Velero orchestrates cluster backups against two storage locations -- Garage inside the cluster for fast local recovery, and an AWS S3 bucket for offsite copies that survive losing the NAS.

```mermaid
flowchart LR
    subgraph cluster["Kubernetes Cluster"]
        resources["Kubernetes Resources"] --> velero["Velero"]
        pvcData["PVC Data\n(NFS Volumes)"] --> velero
        etcdCron["etcd-backup\nCronJob"]
    end

    velero -->|"local BSL (default)"| garage["Garage\n(in-cluster S3)"]
    velero -->|"offsite BSL"| s3["AWS S3\nvelero-offsite-homelab"]
    garage --> nfsStorage["NFS Storage\n50Gi data + metadata snapshots (nfs-client)"]
    etcdCron -->|"snapshot + PKI"| nfsSnap["NFS\netcd-snapshots PVC"]
    etcdCron -->|"upload"| s3
```

### Components

| Component | Namespace | Purpose |
|-----------|-----------|---------|
| Velero | `backups` | Backup orchestration, scheduling, and restore |
| Garage | `garage` | S3-compatible object storage backend (on-site), shared with Loki |
| AWS S3 | -- | Offsite backup target (`velero-offsite-homelab`, us-east-1) |
| Velero AWS Plugin | `backups` | S3 API compatibility layer for both locations |
| Kopia (File System Backup) | `backups` | PVC data backup via file system copy |
| etcd-backup CronJob | `backups` | Nightly etcd snapshot + PKI tarball, to NFS and S3 |
| restore-test CronJob | `backups` | Nightly restore of the backup volumes into a sandbox, checked in tiers ([restore test](../infrastructure/restore-test.md)) |

### Backup Storage Locations

| Name | Provider | Bucket | Prefix | Region |
|------|----------|--------|--------|--------|
| `local` (default) | aws (Garage) | `velero` | -- | `garage` (path-style) |
| `offsite` | aws (S3) | `velero-offsite-homelab` | `velero` | `us-east-1` |

!!! warning "The offsite prefix is load-bearing"
    Velero rejects a bucket containing unknown top-level directories. The etcd CronJob writes `etcd-snapshots/` to the root of the same bucket, so the offsite location **must** keep its `velero` prefix. Without it the location goes `Unavailable` and every offsite backup fails validation -- silently, for as long as nobody looks.

## Garage Configuration

Garage runs as a **single node** in its own `garage` namespace ([ADR-039](../decisions/039-shared-object-storage.md)), providing an S3-compatible API that Velero uses as its `local` backup storage location. See [Garage](../infrastructure/garage.md).

| Setting | Value |
|---------|-------|
| Namespace | `backups` |
| Mode | Single node, `replication_factor = 1` |
| Metadata | SQLite on a 1Gi `local-path` PVC, snapshotted every 6 hours to a 1Gi `nfs-client` PVC |
| Data | 50Gi PVC (`nfs-client`) |
| Credentials | ExternalSecret (`garage-secrets`, synced from Vault `infrastructure/garage`) |

## Velero Configuration

Velero uses the AWS plugin to communicate with Garage and AWS over the S3 API. File system backup (powered by Kopia) handles PVC data.

| Setting | Value |
|---------|-------|
| Namespace | `backups` |
| Plugin | `velero-plugin-for-aws` |
| Backup Storage | Garage (`local`) and AWS S3 (`offsite`) |
| Volume Backup Method | File System Backup (Kopia) |
| Node Agent | DaemonSet, tolerates the control-plane taint so it runs on all three nodes |
| Credentials | ExternalSecrets `velero-local-credentials` and `velero-offsite-credentials` |

!!! info "Why Kopia?"
    Velero's file system backup (formerly Restic, now Kopia) copies PVC data at the file level. This works with supported mounted volumes, including NFS, without requiring volume snapshot support from the storage provider.

!!! danger "Kopia cannot read local-path volumes"
    File-system backup skips `hostPath` volumes, which is what the `local-path` provisioner creates. Every *arr config PVC, the Prometheus TSDB, and Uptime Kuma's database are captured as objects holding **no data**, and Velero records this as a warning rather than an error -- so the backup reports `Completed`.

    The application databases are covered instead by the `config-backup` and `uptime-kuma-backup` CronJobs, which dump SQLite through its online backup API onto `nfs-client` volumes that Velero does read. Prometheus TSDB history has no corresponding dump and is not protected. SQLite dumps omit non-database application files; Vault uses daily native Raft snapshots uploaded directly to S3 and verified by read-back. Authentik now has a native PostgreSQL dump and a verified isolated database restore. See [Storage](storage.md#local-path-provisioner).

    Kopia also only reads volumes attached to a **running** pod. Each backup volume is kept mounted by a holder Deployment; without it the mechanism silently captures nothing.

All schedule times below are UTC. Offsite excludes `backups` to avoid copying the local object store's archives; etcd snapshots already have a separate S3 upload.

## Backup Schedules

Three schedules cover granular daily recovery, broad on-site disaster recovery, and an offsite copy.

```mermaid
flowchart TD
    subgraph daily["Daily Stateful (3:00 AM)"]
        dailyTarget["media, monitoring, auth,\nhome-automation"]
        dailyRetention["Retention: 7 days"]
    end

    subgraph weekly["Weekly Full (Sunday 4:00 AM)"]
        weeklyTarget["All namespaces except kube-system,\nkube-public, nfs-provisioner, backups"]
        weeklyRetention["Retention: 30 days"]
    end

    subgraph offsite["Weekly Offsite (Sunday 5:00 AM)"]
        offsiteTarget["media, monitoring, auth, home-automation,\nargocd, vault, external-secrets"]
        offsiteRetention["Retention: 30 days"]
    end

    daily --> garage["Garage\n(local BSL)"]
    weekly --> garage
    offsite --> s3["AWS S3\n(offsite BSL)"]
```

### Schedule Table

| Schedule | Frequency | Time | Namespaces | Retention | Location |
|----------|-----------|------|-----------|-----------|----------|
| `daily-stateful` | Every day | 3:00 AM | `media`, `monitoring`, `auth`, `home-automation` | 7 days | `local` |
| `weekly-full-cluster` | Every Sunday | 4:00 AM | All except `kube-system`, `kube-public`, `nfs-provisioner`, `backups` | 30 days | `local` |
| `weekly-offsite` | Every Sunday | 5:00 AM | `media`, `monitoring`, `auth`, `home-automation`, `argocd`, `vault`, `external-secrets` | 30 days | `offsite` |

The daily backup targets the namespaces with the most frequently changing state. The weekly full backup captures everything on-site; `backups` is excluded from it because backing the local object store up into itself is circular. The offsite backup narrows to what is needed to rebuild from nothing.

!!! note "Schedule label naming"
    Velero prefixes generated backups with the release name, so alert selectors must match `schedule="velero-weekly-offsite"`, not `schedule="weekly-offsite"`.

## etcd Snapshots

Velero backs up Kubernetes API resources, not etcd itself. A separate CronJob in the `backups` namespace covers quorum loss and etcd corruption.

| Setting | Value |
|---------|-------|
| Schedule | `0 2 * * *` (2:00 AM daily) |
| Snapshot image | `registry.k8s.io/etcd` (matched to the cluster's etcd version) |
| Local target | `etcd-snapshots` PVC (`nfs-client`, 1Gi) |
| Offsite target | `s3://velero-offsite-homelab/etcd-snapshots/` |
| Credentials | ExternalSecret (`etcd-backup-credentials`, from `infrastructure/etcd-backup`) |
| Alerting | `EtcdBackupStale` PrometheusRule |

Each run writes `snapshot-<timestamp>.db`, matching `pki-<timestamp>.tar.gz` and `control-plane-<timestamp>.tar.gz` host configuration. It publishes `recovery-<timestamp>.json` only after S3 read-back verification; recovery requires the complete matching set. The job is pinned to the control-plane node, so it cannot run if that node is unschedulable.

See [Disaster Recovery](../runbooks/disaster-recovery.md#etcd-restore-control-plane-corruption) for the restore procedure.

## Backup Flow

```mermaid
sequenceDiagram
    participant schedule as Backup Schedule
    participant velero as Velero Server
    participant k8sApi as Kubernetes API
    participant kopia as Kopia (FSB)
    participant garage as Garage

    schedule->>velero: Trigger scheduled backup
    velero->>k8sApi: Enumerate resources in target namespaces
    k8sApi-->>velero: Resource manifests
    velero->>garage: Store resource manifests
    velero->>kopia: Initiate file system backup for PVCs
    kopia->>kopia: Read PVC data from NFS mounts
    kopia->>garage: Upload PVC data (deduplicated)
    garage-->>velero: Confirm upload
    velero->>velero: Mark backup as Completed
```

## Manual Backup Commands

### Create an On-Demand Backup

```bash
# Backup specific namespaces
velero --namespace backups backup create manual-media-backup \
  --include-namespaces media \
  --default-volumes-to-fs-backup \
  --ttl 168h

# Backup everything (except kube-system, kube-public)
velero --namespace backups backup create manual-full-backup \
  --exclude-namespaces kube-system,kube-public,nfs-provisioner,backups \
  --default-volumes-to-fs-backup \
  --ttl 720h
```

### Check Backup Status

```bash
# List all backups
velero --namespace backups backup get

# Describe a specific backup
velero --namespace backups backup describe manual-media-backup --details

# View backup logs
velero --namespace backups backup logs manual-media-backup
```

### Restore from Backup

```bash
# Restore an entire backup
velero --namespace backups restore create --from-backup manual-media-backup

# Restore specific namespaces from a backup
velero --namespace backups restore create --from-backup manual-full-backup \
  --include-namespaces media

# Restore specific resources
velero --namespace backups restore create --from-backup manual-full-backup \
  --include-namespaces monitoring \
  --include-resources persistentvolumeclaims,persistentvolumes
```

### Check Restore Status

```bash
# List restores
velero --namespace backups restore get

# Describe a specific restore
velero --namespace backups restore describe <restore-name> --details

# View restore logs
velero --namespace backups restore logs <restore-name>
```

!!! warning "Restore considerations"
    Restore into empty, isolated targets and review PV mappings first. Updating an existing Kubernetes object is not equivalent to restoring its database files. Follow [Backup & Restore](../runbooks/backup-and-restore.md) for local-path dumps and WAL handling.

## Disaster Recovery Procedure

Follow the [staged disaster recovery runbook](../runbooks/disaster-recovery.md#complete-cluster-rebuild). It resolves the Vault/ESO/backup-credential bootstrap cycle and separates restoring the old control plane from rebuilding a new cluster. `Retain` preserves NFS directories but does not bind new PVCs to them automatically.

A green backup status is not a restore test. Record an isolated application restore, database integrity, file freshness, and external credential availability before marking recovery work complete.

## Recovery Coverage

The active and retained PVC inventory below separates a captured volume from a demonstrated application recovery. Git recreates deployments and declared configuration; Vault/ESO supply referenced credentials. Neither replaces runtime data omitted from the backup. The weekly offsite schedule includes `media`, `auth`, `monitoring`, `home-automation`, `argocd`, `vault` and `external-secrets`. The local object store (Garage) and the NFS provisioner's root export are deliberately outside that schedule.

| Namespace / PVC | Data and recovery mechanism | Remaining limitation |
|-----------------|-----------------------------|----------------------|
| `media/bazarr-config` | Daily SQLite dump at `bazarr/db/bazarr.db` in the holder volume | The [restore test](../infrastructure/restore-test.md) starts it nightly on production's image, and its API lists every show in the database. `config.yaml` is not captured |
| `media/jellyfin-config` | Daily SQLite dump at `jellyfin/data/data/jellyfin.db`, plus settings, library definitions, plugins and scheduled tasks | The [restore test](../infrastructure/restore-test.md) starts it nightly with its setup already complete. Artwork and metadata are not captured; a library scan fetches them again |
| `media/prowlarr-config` | Daily `prowlarr/prowlarr.db` dump; declared settings in Git | The [restore test](../infrastructure/restore-test.md) starts it nightly, and its API lists every configured application. Indexer definitions download at startup; real tracker credentials unverified |
| `media/radarr-config` | Daily `radarr/radarr.db` dump | The [restore test](../infrastructure/restore-test.md) starts it nightly, and its API lists every movie in the database. Profile recreation by Recyclarr unverified |
| `media/seerr-config` | Daily `seerr/db/db.sqlite3` dump and `settings.json` | The [restore test](../infrastructure/restore-test.md) starts it nightly, initialized from its restored settings. Media-server login and Recyclarr profiles are separate; Seerr connections resolve profile IDs by name; `.backup-preop` is an extra rollback copy, not the active database |
| `media/sonarr-config` | Daily `sonarr/sonarr.db` dump | The [restore test](../infrastructure/restore-test.md) starts it nightly, and its API lists every series in the database. Offsite login and bounded controller recovery verified in a drill; media/integration recovery remains separate |
| `media/tdarr-config` | Daily copy of the latest native archive, with age/CRC checks | The [restore test](../infrastructure/restore-test.md) unpacks it nightly into a scratch server, which lists every library. A drill matched every flow, library, variable and file record and plugin hash; worker execution and media recovery remain unverified |
| `media/config-backups` | NFS staging volume mounted by `config-backup-holder`; daily Garage and weekly S3 | The [restore test](../infrastructure/restore-test.md) restores it from every daily backup and every weekly offsite copy. It holds only the listed databases and settings files |
| `media/media-data` | Shared media/downloads on NFS; deliberately excluded from Velero volume backups | No independent media copy demonstrated; NAS redundancy does not replace a backup |
| `media/recyclarr` | NFS state mounted by the running server, captured by Velero; guide cache refetched at startup; profiles in shared Git configuration | Sonarr profile recreation verified; Radarr recovery remains open |
| `media/downloads-gluetun-config` | Live NFS file backup; VPN settings/credentials also come from Git/Vault | Fresh VPN bootstrap not demonstrated |
| `media/downloads-qbit-config` | Live NFS file backup including qBittorrent configuration/resume state | Offsite configuration/resume state restored to fresh storage using HCP/offsite-etcd credentials; login/history/restart verified; payload recovery and VPN bootstrap remain unverified |
| `auth/data-authentik-postgresql-0` | Native `pg_dump` to `authentik-backups`; raw volume is also captured | Raw live PostgreSQL files are not the database recovery method; preserve Authentik's secret key separately |
| `auth/authentik-backups` | Daily custom-format PostgreSQL archive, mounted by a holder and captured by Velero | The [restore test](../infrastructure/restore-test.md) restores it nightly into Postgres on production's image, with users, groups, applications and flows present. A drill verified emergency login and OIDC code exchange; ordinary login/MFA, clients and proxy/worker recovery remain open |
| `backups/etcd-snapshots` | Daily complete etcd/PKI/host-configuration set, uploaded directly to `etcd-snapshots/` in S3 | Seven completed sets retained. The [restore test](../infrastructure/restore-test.md) restores the newest set daily and its S3 copy weekly; offsite static control-plane boot, normal node registration and Cilium networking verified on replacement VMs; combined offsite qBittorrent recovery verified on those fresh machines; other application coverage remains open |
| `garage/garage-data` | Local Velero object store data and Loki's chunks | Excluded from offsite to avoid recursive copying; recover applications from independent S3 copies. Logs are not backed up |
| `garage/garage-meta` | Garage SQLite metadata on `local-path`, snapshotted every 6 hours to `garage/garage-snapshots` | Skipped by Velero like other local-path volumes; rebuilding on another node requires restoring the latest snapshot with the data volume |
| `home-automation/home-assistant-config` | `local-path` `/config` with the recorder database; skipped by Velero like other local-path volumes | Recovered only from Home Assistant's native encrypted backups; restoring one into Home Assistant unverified |
| `home-automation/home-assistant-backups` | Home Assistant's native encrypted backups on NFS, mounted by `home-assistant-backup-holder` and captured daily and weekly offsite by Velero | The [restore test](../infrastructure/restore-test.md) decrypts the newest backup nightly with the key from Vault and finds Home Assistant's configuration inside. Restoring it into Home Assistant unverified |
| `monitoring/kube-prometheus-stack-grafana` | Live NFS volume backup; provisioned dashboards/datasources in Git | SQLite consistency and recovery of non-provisioned settings unverified |
| `monitoring/prometheus-kube-prometheus-stack-prometheus-db-prometheus-kube-prometheus-stack-prometheus-0` | Local-path TSDB, skipped by Velero | Historical metrics have no independent backup |
| `monitoring/storage-loki-0` | `local-path` write-ahead log, excluded from Velero; chunks and index in Garage's `loki` bucket | Not backed up: logs are kept 7 days, and losing the node loses only logs not yet flushed to Garage |
| `monitoring/uptime-kuma-data` | Daily SQLite online dump to `uptime-kuma-backups` | The [restore test](../infrastructure/restore-test.md) starts it nightly. Production holds no monitors or status pages, so there is nothing further to compare |
| `monitoring/uptime-kuma-backups` | NFS dump staging volume mounted by its holder | The [restore test](../infrastructure/restore-test.md) restores it from every daily backup and every weekly offsite copy |
| `nfs-provisioner/pvc-nfs-provisioner-nfs-subdir-external-provisioner` | Root export mount used by the provisioner | Not a separate copy of child PVC data; reconstruct provisioning from Git |
| `vault/vault-raft-data` | Daily native online snapshot to S3, independent of Velero/NFS | The [restore test](../infrastructure/restore-test.md#vault) restores the newest S3 snapshot into a scratch Vault monthly, unseals it with the production KMS key and reads a canary secret. HCP-independent credential escrow remains open |
| `vault/data-vault-0` | Retained, unmounted pre-cutover file backend | Historical recovery material only; receives no new writes and is not a current rollback |

Pods without persistent data rely on Git and their external secret sources. Retained/released PV directories are not automatically rebound or validated by this inventory; preserve and identify them before attempting recovery. ConfigMaps and Secret objects may exist in a Velero backup, but that does not demonstrate that independent bootstrap credentials are available during site loss.

### Schedule Limits and Verified Contents

SQLite/native dumps and the Authentik logical dump run daily before the 03:00 UTC local backup. Most application offsite data is uploaded weekly at 05:00 UTC Sunday, so an offsite recovery point can be roughly seven days old plus the dump-to-upload interval. Vault native snapshots upload daily at 01:30 UTC and expire current objects after 30 days; etcd snapshots upload daily and retain seven completed sets. These are implementation limits, not agreed acceptable data-loss or recovery-time targets. Set those targets before claiming the schedules meet them.

`recovery-verify-20260921` completed with all 42 PodVolumeBackups complete and no errors. Its 30 warnings comprised 20 completed-job volumes, nine unsupported local-path volumes and one unused ArgoCD volume. The local-path warnings correspond to the seven media config PVCs, Uptime Kuma and Prometheus; the first eight have separate dump/archive paths, while Prometheus history remains unprotected. Do not globally suppress these warnings: a new unsupported stateful volume would be a real coverage gap.

The downloaded S3 media holder contained the canonical dumps for Bazarr, Jellyfin, Prowlarr, Radarr, Seerr and Sonarr; each passed SQLite integrity checks. Tdarr's 501-entry native archive passed ZIP CRC validation, and its primary `DB2/SQL/database.db` passed SQLite integrity checking. These checks establish readable contents, not application recovery. The later `authentik-logical-20260921` backup separately captured the newly added logical PostgreSQL dump; its [restore evidence](../runbooks/backup-and-restore.md#authentik-postgresql-recovery) records the database-level checks.
