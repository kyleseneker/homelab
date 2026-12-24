# Backups

How the backup mechanisms fit together ([ADR-013](../decisions/013-backup-strategy.md)). Velero writes to Garage on-site ([ADR-025](../decisions/025-garage-velero-local-backups.md)) and to AWS S3 offsite. etcd and Vault have their own snapshot jobs, application databases are dumped onto volumes Velero can read, and the [restore test](../infrastructure/restore-test.md) restores the results on a schedule ([ADR-034](../decisions/034-restore-testing.md)). Procedures live in [Backup & Restore](../runbooks/backup-and-restore.md) and [Disaster Recovery](../runbooks/disaster-recovery.md).

## Backup Architecture

Garage gives fast local recovery. The S3 bucket holds the copies that survive losing the NAS.

```mermaid
flowchart LR
    subgraph cluster["Kubernetes Cluster"]
        resources["Kubernetes Resources"] --> velero["Velero"]
        pvcData["PVC Data\n(NFS Volumes)"] --> velero
        dumps["Application\ndump CronJobs"] --> pvcData
        etcdCron["etcd-backup\nCronJob"]
        vaultCron["vault-snapshot\nCronJob"]
    end

    velero -->|"local BSL (default)"| garage["Garage\n(in-cluster S3)"]
    velero -->|"offsite BSL"| s3["AWS S3\nvelero-offsite-homelab"]
    garage --> nfsStorage["NFS\n(garage-data)"]
    etcdCron -->|"snapshot + PKI"| nfsSnap["NFS\netcd-snapshots PVC"]
    etcdCron -->|"upload"| s3
    vaultCron -->|"upload"| s3
```

### Components

| Component | Namespace | Purpose |
|-----------|-----------|---------|
| [Velero](../infrastructure/velero.md) | `backups` | Schedules, backup and restore of Kubernetes objects and volume data through Kopia file-system backup |
| [Garage](../infrastructure/garage.md) | `garage` | On-site S3-compatible target, shared with Loki |
| AWS S3 | -- | Offsite target (`velero-offsite-homelab`, us-east-1) for Velero and the etcd and Vault snapshots |
| [etcd-backup](../infrastructure/etcd-backup.md) CronJob | `backups` | Daily etcd snapshot with PKI and control-plane configuration, to NFS and S3 |
| `vault-snapshot` CronJob ([Vault](../infrastructure/vault.md#backup)) | `vault` | Daily native Raft snapshot, uploaded to S3 and verified by read-back |
| Application dumps | `media`, `monitoring`, `auth`, `home-automation` | Daily SQLite and PostgreSQL dumps, and Home Assistant's own encrypted backups, on NFS volumes Velero reads |
| [restore-test](../infrastructure/restore-test.md) CronJobs | `backups` | Scheduled restores of the backup volumes, etcd snapshots and Vault snapshot into a sandbox, checked in tiers |

### Backup Storage Locations

| Name | Provider | Bucket | Prefix | Region |
|------|----------|--------|--------|--------|
| `local` (default) | aws (Garage) | `velero` | -- | `garage` (path-style) |
| `offsite` | aws (S3) | `velero-offsite-homelab` | `velero` | `us-east-1` |

!!! warning "The offsite prefix is load-bearing"
    Velero rejects a bucket containing unknown top-level directories. The etcd and Vault snapshot jobs write `etcd-snapshots/` and `vault-raft-snapshots/` to the root of the same bucket, so the offsite location **must** keep its `velero` prefix. Without it the location goes `Unavailable` and every offsite backup fails validation.

## Volume Data

Velero's file-system backup, powered by Kopia, copies PVC data at the file level. It works with mounted volumes, NFS included, without volume snapshot support from the storage provider.

Applications with databases are backed up through their own exports rather than their volumes, because copying a database's files while it writes can produce a corrupt copy. The [volume policy](../infrastructure/velero.md#volume-backup) skips every `proxmox-lvm` volume, and the exports land on volumes Velero does copy:

- The `config-backup` and `uptime-kuma-backup` CronJobs dump SQLite through its online backup API onto `nfs-client` volumes. The dumps leave out non-database application files.
- Authentik writes a native PostgreSQL dump, and Home Assistant its own encrypted backups, to NFS.
- Vault uploads Raft snapshots straight to S3, and Garage snapshots its metadata to NFS every 6 hours.
- Prometheus's history has no export and is not backed up.

Kopia reads only volumes attached to a running pod, so a holder Deployment keeps each export volume mounted. A new `proxmox-lvm` claim needs its own export before it holds data that matters.

## Backup Schedules

Three Velero schedules cover daily recovery of stateful namespaces, a broad on-site copy and an offsite copy. [Velero](../infrastructure/velero.md) holds the cron expressions and retention. Times are UTC.

```mermaid
flowchart TD
    subgraph daily["Daily Stateful (3:00 AM)"]
        dailyTarget["media, monitoring, auth,\nhome-automation"]
        dailyRetention["Retention: 7 days"]
    end

    subgraph weekly["Weekly Full (Sunday 4:00 AM)"]
        weeklyTarget["All namespaces except kube-system,\nkube-public, nfs-provisioner, backups,\ngarage, restore-sandbox"]
        weeklyRetention["Retention: 30 days"]
    end

    subgraph offsite["Daily Offsite (5:00 AM)"]
        offsiteTarget["media, monitoring, auth, home-automation,\nargocd, vault, external-secrets"]
        offsiteRetention["Retention: 30 days"]
    end

    daily --> garage["Garage\n(local BSL)"]
    weekly --> garage
    offsite --> s3["AWS S3\n(offsite BSL)"]
```

The daily backup targets the namespaces whose state changes most. The weekly full backup captures everything else on-site. It leaves out `backups` and `garage`, because backing the local object store up into itself is circular, and the restore test's scratch `restore-sandbox`. The offsite backup narrows to what is needed to rebuild from nothing; etcd and Vault snapshots reach S3 through their own jobs.

!!! note "Schedule label naming"
    Velero prefixes generated backups with the release name, so alert selectors must match `schedule="velero-daily-offsite"`, not `schedule="daily-offsite"`.

## etcd Snapshots

Velero backs up Kubernetes API resources, not etcd itself. The [etcd-backup](../infrastructure/etcd-backup.md) CronJob covers quorum loss and etcd corruption. Each run writes a snapshot, the matching PKI and control-plane configuration and a recovery manifest to NFS, then publishes the set to S3 only after reading it back. It runs on the control-plane node, so it cannot run while that node is unschedulable. Recovery follows [Disaster Recovery](../runbooks/disaster-recovery.md#etcd-restore-control-plane-corruption).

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

A `Completed` backup is not a restore test. Velero completes a backup even when it skipped volumes it could not read, which is why the restore test checks the restored contents and not the backup status.

## Recovery Coverage

The inventory below separates a captured volume from a demonstrated application recovery. Git recreates deployments and declared configuration, and Vault and ESO supply referenced credentials. Neither replaces runtime data missing from the backup. [ADR-041](../decisions/041-recovery-objectives.md) assigns each kind of data a tier and recovery objectives. The local object store (Garage) and the NFS provisioner's root export are deliberately outside the offsite schedule.

| Namespace / PVC | Data and recovery mechanism | Remaining limitation |
|-----------------|-----------------------------|----------------------|
| `media/bazarr-config` | Daily SQLite dump at `bazarr/db/bazarr.db` in the holder volume | The [restore test](../infrastructure/restore-test.md) starts it nightly on production's image, and its API lists every show in the database. `config.yaml` is not captured; its [Arrchitect resource](../apps/arrchitect.md) declares the settings and its API key comes from Vault |
| `media/jellyfin-config` | Daily SQLite dump at `jellyfin/data/data/jellyfin.db`, plus settings, library definitions, plugins and scheduled tasks | The restore test starts it nightly with its setup already complete. Artwork and metadata are not captured; a library scan fetches them again |
| `media/prowlarr-config` | Daily `prowlarr/prowlarr.db` dump; declared settings in Git | The restore test starts it nightly, and its API lists every configured application. Indexer definitions download at startup; real tracker credentials unverified |
| `media/radarr-config` | Daily `radarr/radarr.db` dump | The restore test starts it nightly, and its API lists every movie in the database. Profile recreation by Recyclarr unverified |
| `media/seerr-config` | Daily `seerr/db/db.sqlite3` dump and `settings.json` | The restore test starts it nightly, initialized from its restored settings. Media-server login and Recyclarr profiles are separate; Seerr connections resolve profile IDs by name |
| `media/sonarr-config` | Daily `sonarr/sonarr.db` dump | The restore test starts it nightly, and its API lists every series in the database. Media and integration recovery unverified |
| `media/tdarr-config` | Daily native archive, which the dump job asks Tdarr to create through its API and copies after age and CRC checks | The restore test unpacks it nightly into a scratch server, which lists every library. Worker execution and media recovery unverified |
| `media/config-backups` | NFS staging volume mounted by `config-backup-holder`; daily to Garage and to S3 | The restore test restores it from every daily backup, and from the newest offsite copy each week. It holds only the listed databases and settings files |
| `media/media-data` | Shared media and downloads on NFS; deliberately excluded from Velero volume backups | No independent media copy; NAS redundancy does not replace a backup |
| `media/recyclarr` | NFS state mounted by the running server, captured by Velero; guide cache refetched at startup; profiles in shared Git configuration | Profile recreation unverified |
| `media/downloads-gluetun-config` | Live NFS file backup; VPN settings and credentials also come from Git and Vault | Fresh VPN bootstrap unverified |
| `media/downloads-qbit-config` | Live NFS file backup including qBittorrent configuration and resume state | Payload recovery and VPN bootstrap unverified |
| `auth/data-authentik-postgresql-0` | Native `pg_dump` to `authentik-backups`; raw volume is also captured | Raw live PostgreSQL files are not the database recovery method; preserve Authentik's secret key separately |
| `auth/authentik-backups` | Daily custom-format PostgreSQL archive, mounted by a holder and captured by Velero | The restore test restores it nightly into Postgres on production's image, with users, groups, applications and flows present. Login, MFA, clients and outpost recovery unverified |
| `backups/etcd-snapshots` | Daily complete etcd, PKI and host-configuration set, uploaded to `etcd-snapshots/` in S3 | Seven completed sets retained. The restore test restores the newest set daily and its S3 copy weekly. The [control-plane drill](../runbooks/recovery-drills.md) rehearses a full control-plane recovery from it |
| `garage/garage-data` | Local Velero object store data and Loki's chunks | Excluded from Velero to avoid recursive copying; recover applications from the independent S3 copies. Logs are not backed up |
| `garage/garage-meta` | Garage SQLite metadata on `proxmox-lvm`, snapshotted every 6 hours to `garage/garage-snapshots` | Skipped by Velero like other `proxmox-lvm` volumes; losing the volume requires restoring the latest snapshot with the data volume |
| `home-automation/home-assistant-config` | `proxmox-lvm` `/config` with the recorder database; skipped by Velero like other `proxmox-lvm` volumes | Recovered only from Home Assistant's native encrypted backups; restoring one into Home Assistant unverified |
| `home-automation/home-assistant-backups` | Home Assistant's native encrypted backups on NFS, mounted by `home-assistant-backup-holder` and captured daily on site and offsite by Velero | The restore test decrypts the newest backup nightly with the key from Vault and finds Home Assistant's configuration inside. Restoring it into Home Assistant unverified |
| `monitoring/alertmanager-kube-prometheus-stack-alertmanager-db-alertmanager-kube-prometheus-stack-alertmanager-0` and `-1` | `proxmox-lvm` silences and notification log, skipped by Velero | Not backed up. Each replica holds a copy, and losing both loses only silences |
| `monitoring/kube-prometheus-stack-grafana` | Live NFS volume backup; provisioned dashboards and datasources in Git | SQLite consistency and recovery of non-provisioned settings unverified |
| `monitoring/prometheus-kube-prometheus-stack-prometheus-db-prometheus-kube-prometheus-stack-prometheus-0` and `-1` | `proxmox-lvm` TSDB, skipped by Velero | Not backed up. Each replica holds its own copy, and losing both loses the metrics history |
| `monitoring/storage-loki-0` | `proxmox-lvm` write-ahead log, skipped by Velero; chunks and index in Garage's `loki` bucket | Not backed up. Logs are kept 7 days, and losing the volume loses only logs not yet flushed to Garage |
| `monitoring/uptime-kuma-data` | Daily SQLite online dump to `uptime-kuma-backups` | The restore test starts it nightly. Production holds no monitors or status pages, so there is nothing further to compare |
| `monitoring/uptime-kuma-backups` | NFS dump staging volume mounted by its holder | The restore test restores it from every daily backup, and from the newest offsite copy each week |
| `nfs-provisioner/pvc-nfs-provisioner-nfs-subdir-external-provisioner` | Root export mount used by the provisioner | Not a separate copy of child PVC data; reconstruct provisioning from Git |
| `vault/vault-raft-data` | Daily native online snapshot to S3, independent of Velero and NFS | The restore test restores the newest S3 snapshot into a scratch Vault monthly, unseals it with the production KMS key and reads a canary secret ([details](../infrastructure/restore-test.md#vault)). HCP-independent credential escrow remains open |
| `vault/data-vault-0` | Retained, unmounted pre-Raft file backend | Old recovery material only; receives no new writes and is not a current rollback |

Pods without persistent data rely on Git and their external secret sources. Retained or released PV directories are not automatically rebound or validated by this inventory; identify and preserve them before attempting recovery. Secret objects in a Velero backup do not prove that independent bootstrap credentials are available during site loss.

### Schedule Limits

The SQLite, native and Authentik dumps run daily before the 03:00 UTC local backup. Velero copies them to S3 at 05:00 UTC, so an offsite recovery point is at most a day old plus the dump-to-upload interval. Vault snapshots upload daily at 01:30 UTC and current objects expire after 30 days. etcd snapshots upload daily and keep seven completed sets. [ADR-041](../decisions/041-recovery-objectives.md) sets the recovery objectives these schedules must meet.
