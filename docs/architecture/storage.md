# Storage

How the cluster stores data: the NFS provisioner, Proxmox disks, the shared media volume and the NAS folder layout ([ADR-006](../decisions/006-nfs-local-path-storage.md), [ADR-040](../decisions/040-proxmox-csi-volumes.md)).

## Storage Architecture

```mermaid
flowchart TD
    subgraph nas["UniFi NAS"]
        nfsExport["Media NFS share"]
        libraryDir["library/\n(shared-data-pv.yml)"]
        pvcDirs["Per-PVC directories"]
        nfsExport --- libraryDir
        nfsExport --- pvcDirs
    end

    subgraph pve["Proxmox Host"]
        thinPool["local-lvm thin pool"]
    end

    subgraph k8sCluster["Kubernetes Cluster"]
        nfsProv["NFS Subdir External Provisioner"]
        csiPlugin["Proxmox CSI Plugin"]
        scNfsClient["StorageClass: nfs-client"]
        scProxmox["StorageClass: proxmox-lvm"]

        subgraph sharedVol["Shared Media Volume"]
            mediaPV["PV: media-data (10Ti)"]
            mediaPVC["PVC: media-data"]
        end

        subgraph nfsVols["NFS Volumes"]
            backupPVC["PVC: config-backups"]
            otherPVC["PVC: Garage, Grafana, ..."]
        end

        subgraph diskVols["Proxmox Disk Volumes"]
            sonmediaPVC["PVC: sonarr-config"]
            radmediaPVC["PVC: radarr-config"]
            moreDiskPVC["PVC: ..."]
        end

        subgraph appPods["Application Pods"]
            jellyfin["Jellyfin"]
            sonarr["Sonarr"]
            radarr["Radarr"]
            tdarr["Tdarr"]
            otherApps["..."]
        end
    end

    libraryDir --> mediaPV
    pvcDirs --> nfsProv
    nfsProv --> scNfsClient
    scNfsClient --> nfsVols
    thinPool --> csiPlugin
    csiPlugin --> scProxmox
    scProxmox --> diskVols
    mediaPVC --> appPods
    nfsVols --> appPods
    diskVols --> appPods
```

The NAS exports one NFS share at `192.168.10.10` on the Homelab VLAN. The shared media volume mounts its `library` directory, and the provisioner creates per-PVC directories at its root. The share is exported only to the node addresses, 192.168.10.50 to .52, so a replacement node must reuse one of those addresses or be added to the export.

## Storage Provisioners

### NFS Subdir External Provisioner

The [NFS provisioner](../infrastructure/nfs-provisioner.md) creates a PersistentVolume for each claim as a subdirectory of the share. Its `nfs-client` StorageClass is the cluster default and uses the `Retain` reclaim policy.

The path pattern `${.PVC.namespace}-${.PVC.name}` gives predictable directory names. A PVC named `config-backups` in the `media` namespace lives in `media-config-backups`. Some older volumes keep `arr-arr-` directory names from the namespace's earlier name.

!!! warning "Released PVs share directories with live ones"
    Because the path pattern derives the directory from the *claim* name, a deleted-and-recreated PVC of the same name reuses the same directory. `Retain` means the old PV stays `Released` while pointing at data the new PV is actively writing. Never delete the backing directory when cleaning up a `Released` PV without first confirming no `Bound` PV shares it.

### Proxmox CSI Plugin

The [Proxmox CSI plugin](../infrastructure/proxmox-csi.md) provisions each claim as a disk in the Proxmox host's `local-lvm` thin pool and attaches it to the node that runs the claim's pod. It holds data that needs a local filesystem. The media applications run SQLite in WAL mode, which coordinates through a memory-mapped `-shm` file that SQLite does not support over a network filesystem, so their databases cannot live on NFS.

| Setting | Value |
|---------|-------|
| StorageClass Name | `proxmox-lvm` |
| Volume Binding Mode | WaitForFirstConsumer |
| Reclaim Policy | Retain |
| Filesystem | ext4 |
| Expansion | Online, by raising the claim's request |

Applications using this StorageClass define their PVCs as standalone kustomize resources and reference them with `existingClaim` in their Helm values.

When a worker drains, a pod with a `proxmox-lvm` claim restarts on the other worker, and its disk moves with it in about 20 seconds. The disks belong to the host rather than to a node VM, so a worker can be rebuilt without moving data. Jellyfin and Tdarr run only on the worker with the iGPU.

Velero skips these volumes. The applications' nightly exports are their backup ([Backups](backups.md#volume-data)).

## Shared Media Volume (media-data)

The media applications share one 10Ti PersistentVolume, `media-data`, backed by the share's `library` directory (`k8s/clusters/homelabk8s01/apps/media/prereqs/shared-data-pv.yml`). It is `ReadWriteMany`, and its PVC lives in `media`.

Paths match across the stack. Sonarr and Radarr mount the whole volume at `/data`, so they can hardlink or atomically move completed downloads into the library instead of copying them. Tdarr also mounts it whole, so a finished file is renamed from its cache into the library instead of copied. Every other application mounts only the subdirectory it uses, at the same path, and Jellyfin mounts the library read-only.

## NAS Folder Structure

Downloads and the library sit under one `/data` root:

```
/data/
  torrents/
    incomplete/
    movies/
    tv/
  media/
    movies/
    tv/
```

### Path Mapping by Application

| Application | Mount Path | Access | Uses |
|------------|-----------|--------|------|
| qBittorrent | `/data/torrents` | Read-write | Downloads into `/data/torrents/incomplete`, then `/data/torrents/<category>` |
| Unpackerr | `/data/torrents` | Read-write | Extracts archives in `/data/torrents` |
| Sonarr | `/data` | Read-write | Manages `/data/media/tv`, imports from `/data/torrents/tv` |
| Radarr | `/data` | Read-write | Manages `/data/media/movies`, imports from `/data/torrents/movies` |
| Bazarr | `/data/media` | Read-write | Reads media files and writes subtitles next to them |
| Jellyfin | `/data/media` | Read-only | Serves the library |
| Tdarr | `/data` | Read-write | Transcodes library files in place |

## Per-Application Config Volumes

Each application has its own PVC for configuration and database storage. SQLite-backed volumes use `proxmox-lvm`.

| Application | PVC Name | StorageClass | Size |
|------------|----------|-------------|------|
| Jellyfin | `jellyfin-config` | `proxmox-lvm` | 5Gi |
| Sonarr | `sonarr-config` | `proxmox-lvm` | 5Gi |
| Radarr | `radarr-config` | `proxmox-lvm` | 5Gi |
| Seerr | `seerr-config` | `proxmox-lvm` | 5Gi |
| Tdarr | `tdarr-config` | `proxmox-lvm` | 5Gi |
| Prowlarr | `prowlarr-config` | `proxmox-lvm` | 1Gi |
| Bazarr | `bazarr-config` | `proxmox-lvm` | 1Gi |
| Home Assistant | `home-assistant-config` | `proxmox-lvm` | 5Gi |
| Uptime Kuma | `uptime-kuma-data` | `proxmox-lvm` | 1Gi |
| qBittorrent | `downloads-qbit-config` | `nfs-client` | 1Gi |
| Gluetun | `downloads-gluetun-config` | `nfs-client` | 256Mi |
| Recyclarr | `recyclarr-state` | `nfs-client` | 256Mi |
| Config backups | `config-backups` | `nfs-client` | 2Gi |
| Uptime Kuma backups | `uptime-kuma-backups` | `nfs-client` | 1Gi |
| Home Assistant backups | `home-assistant-backups` | `nfs-client` | 10Gi |

## Infrastructure Storage

| Component | PVC | StorageClass | Size | Purpose |
|-----------|-----|--------------|------|---------|
| Prometheus | `prometheus-kube-prometheus-stack-prometheus-db-prometheus-kube-prometheus-stack-prometheus-0` and `-1` | `proxmox-lvm` | 25Gi each | Metrics time-series data |
| Alertmanager | `alertmanager-kube-prometheus-stack-alertmanager-db-alertmanager-kube-prometheus-stack-alertmanager-0` and `-1` | `proxmox-lvm` | 1Gi each | Silences and notification log |
| Loki | `storage-loki-0` | `proxmox-lvm` | 10Gi | Write-ahead log and working files; chunks and index live in Garage |
| Grafana | `kube-prometheus-stack-grafana` | `nfs-client` | 2Gi | Dashboards and data source configuration |
| Garage | `garage-data` | `nfs-client` | 50Gi | S3 object storage: Velero's local backups and Loki's chunks |
| Garage | `garage-snapshots` | `nfs-client` | 1Gi | Garage metadata snapshots |
| Garage | `garage-meta` | `proxmox-lvm` | 1Gi | Garage SQLite metadata, kept off NFS |
| etcd snapshots | `etcd-snapshots` | `nfs-client` | 1Gi | Nightly etcd snapshots + PKI tarballs |
| Authentik | `data-authentik-postgresql-0` | `nfs-client` | 5Gi | Identity provider database |
| Authentik backups | `authentik-backups` | `nfs-client` | 2Gi | Daily PostgreSQL dumps |
| Vault | `vault-raft-data` | `proxmox-lvm` | 1Gi | Integrated (Raft) storage for KV v2 secrets |
| Vault | `data-vault-0` | `nfs-client` | 1Gi | Retained pre-Raft file backend; unmounted |

Prometheus is on `proxmox-lvm` because heavy random TSDB I/O over NFS degrades queries and risks corruption. The trade-off is that its history is outside the backup path. Its size retention caps persisted blocks only. The WAL and head need more space, so the claim is larger than the cap, and the volume usage alerts warn before it fills.

Prometheus and Alertmanager each run two replicas, one per worker, each with its own `proxmox-lvm` volume. While a node is drained its replicas wait for it and the others keep alerting, and alerting never waits on the NAS.

Loki's write-ahead log is on `proxmox-lvm` for a similar reason. It holds files open for long periods, and a NAS reboot can leave it with a stale NFS file handle. Its chunks and index reach the NAS through Garage's S3 API instead ([ADR-038](../decisions/038-loki-object-storage.md)).
