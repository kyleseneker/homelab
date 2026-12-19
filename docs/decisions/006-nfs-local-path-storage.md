# ADR-006: NFS and Local-Path Storage

## Status

Accepted. Node-local volumes are set by [ADR-040](040-proxmox-csi-volumes.md).

## Context

The cluster needs persistent storage for application configuration, databases, media files, and backups. The storage solution must support dynamic provisioning and shared access for the media stack's hardlink-based workflow.

## Decision

Use two storage provisioners, each suited to its workload:

- **NFS Subdir External Provisioner** (`nfs-client` StorageClass): Default for shared service data; the media library uses a separately defined static NFS PV. Backed by the Unifi NAS with a Retain reclaim policy.
- **Rancher Local-Path Provisioner** (`local-path` StorageClass): Node-local storage for applications with SQLite WAL databases (including Sonarr and Radarr), Prometheus TSDB, and other embedded stores and write-ahead logs such as Vault's Raft storage, Garage's metadata, Loki's write-ahead log and Alertmanager's silences. Uses `WaitForFirstConsumer` binding and a Retain reclaim policy. Data stored at `/opt/local-path-provisioner/` on worker nodes.

## Alternatives Considered

- **Longhorn**: Distributed block storage with replication. Provides HA at the storage layer but consumes significant CPU, memory, and disk on each node. On a single-host cluster (all VMs on one physical machine), replication provides no real durability benefit.
- **Rook-Ceph**: Enterprise-grade distributed storage. Even heavier than Longhorn. Designed for multi-node clusters with dedicated storage disks.
- **local-path-provisioner only**: Simple and fast but ties PVCs to specific nodes with no failover. Media files would need to be on every node or use a shared mount. Used selectively where SQLite WAL shared-memory coordination or database storage requirements need a local filesystem.
- **Direct NFS PVs**: Manual PV/PVC creation per application without dynamic provisioning. Works but doesn't scale and requires manual intervention for each new app.

## Rationale

- **Pre-existing NAS**: The Unifi NAS already hosts the media library. Using it as the storage backend avoids duplicating data and leverages existing hardware.
- **Shared media volume**: The *arr stack requires all applications (Sonarr, Radarr, qBittorrent, Jellyfin, Tdarr) to access the same filesystem for hardlinks and atomic moves. NFS naturally supports this via a shared PVC (`media-data`).
- **Dynamic provisioning**: The provisioner creates per-app subdirectories automatically using a `${namespace}-${pvcname}` path pattern.
- **Retain policy**: Data remains available after a claim is deleted. A replacement claim must be rebound to the retained volume or its existing storage path.
- **Simplicity**: No distributed storage overhead. On a single physical host, NFS to an external NAS is the simplest reliable option.

## Consequences

- NFS latency spikes can cause probe failures. Application health check timeouts must accommodate storage latency. The UniFi router and NAS install firmware updates automatically overnight, and each reboot pauses I/O on the `hard` NFS mounts for up to about seven minutes. A liveness probe on an NFS-backed database must outlast that pause; Authentik's Postgres allows ten minutes.
- Applications with SQLite databases use `local-path` instead of `nfs-client` for their config volumes. NFS does implement POSIX byte-range locking (NLM in NFSv3, integrated into the protocol in NFSv4), but these databases run in WAL mode, and WAL coordinates through a memory-mapped `-shm` file that is only coherent between processes on the same host. SQLite does not support WAL over a network filesystem. Sonarr, Radarr, Lidarr and Readarr separately warn against network storage for their databases. Prometheus's TSDB and Loki's write-ahead log use `local-path` for the same class of reason (ADR-011, ADR-038).
- Local-path volumes are tied to a specific worker node. If a pod reschedules to a different node, it cannot access the data.
- Velero's Kopia file-system backup skips the `hostPath` volumes created by local-path-provisioner. Local-path data that must survive node loss therefore needs an application-level backup written onto an `nfs-client` volume for Velero to capture (ADR-013).
- The NAS is a single point of failure for NFS-backed data; local-path data instead shares the compute/VM disk failure domain. A backup strategy for persistent data is essential to mitigate this risk.
