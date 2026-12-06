# Local-Path Provisioner

The Rancher Local-Path Provisioner creates node-local PersistentVolumes backed by a directory on the node's disk. It holds databases that should not run over NFS ([ADR-006](../decisions/006-nfs-local-path-storage.md)).

## Details

| Field | Value |
|-------|-------|
| Type | Plain manifests in `k8s/components/local-path-provisioner` (`sourceType: git`) |
| Image | `rancher/local-path-provisioner:v0.0.38` |
| Namespace | `local-path-storage` |
| StorageClass | `local-path` |
| Volume binding mode | `WaitForFirstConsumer` |
| Reclaim policy | `Retain` |
| Node path | `/opt/local-path-provisioner` |
| Helper image | `busybox:1.38` |

## Why Not NFS

Every *arr application stores its configuration in SQLite running in WAL mode. WAL coordinates readers and writers through a memory-mapped `-shm` file, and a network filesystem does not provide memory-mapped shared coordination. This is a separate problem from byte-range locking. NFSv4 implements locking, but WAL does not use it. On NFS the result is lock contention and a risk of corruption.

The Prometheus TSDB is on `local-path` for a different reason: heavy random I/O over NFS degrades queries and risks TSDB corruption. Loki's write-ahead log, Vault's Raft storage and Garage's SQLite metadata are local for the same kinds of reasons.

## Consequences

**Pods are pinned to a node.** `WaitForFirstConsumer` binds the volume where the pod first schedules. That pod cannot move afterwards. If the node is lost, the workload cannot start until the node returns.

**Volumes are not backed up.** Velero's Kopia file-system backup cannot read `hostPath` volumes. Every `local-path` PVC is captured as a PVC and PV object holding no data. Velero logs this as a *warning*, and the backup still reports `Completed`.

!!! danger "A restore recreates these volumes empty"
    Coverage comes from the application layer instead. `config-backup` dumps each *arr SQLite database nightly through SQLite's online backup API onto an `nfs-client` volume Velero does read, and `uptime-kuma-backup` does the same for `kuma.db`. Home Assistant writes its own encrypted backups to an `nfs-client` volume. Vault snapshots go straight to S3, and Garage snapshots its metadata to an `nfs-client` volume. The Prometheus TSDB and Loki's write-ahead log are left uncovered on purpose.

    The dump volumes depend on a holder Deployment keeping them mounted. fs-backup only reads volumes attached to a running pod, so without the holder nothing is captured and nothing reports it.

## Consumers

All *arr config PVCs (Jellyfin, Sonarr, Radarr, Prowlarr, Bazarr, Seerr, Tdarr), the Uptime Kuma database, Home Assistant's configuration, the Prometheus TSDB, Loki's write-ahead log, Vault's Raft storage and Garage's metadata. See [Storage](../architecture/storage.md#per-application-config-volumes) for sizes.

## Upstream Documentation

<https://github.com/rancher/local-path-provisioner>
