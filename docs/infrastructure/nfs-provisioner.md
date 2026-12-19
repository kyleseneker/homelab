# NFS Provisioner

The NFS Provisioner creates PersistentVolumes on an NFS share on the NAS. Its `nfs-client` StorageClass is the cluster default.

## Details

| Field | Value |
|-------|-------|
| Chart | `nfs-subdir-external-provisioner` |
| Repository | <https://kubernetes-sigs.github.io/nfs-subdir-external-provisioner> |
| Version | 4.0.18 |
| Namespace | `nfs-provisioner` (CreateNamespace=true) |

## Key Configuration

- **NFS Server**: `192.168.10.10` (Unifi NAS data export, Homelab VLAN)
- **Mount Options**: `vers=3`, `hard`, `intr`
- **StorageClass**: `nfs-client`
    - Set as the cluster default storage class
    - Reclaim policy: `Retain` (volumes are preserved after PVC deletion)
    - Path pattern: `${.PVC.namespace}-${.PVC.name}`, so each directory on the share is named after its namespace and PVC

## Cluster Integration

Any PVC without an explicit `storageClassName` gets an `nfs-client` volume. Its consumers include:

- Backup staging and dump volumes (`config-backups`, `authentik-backups`, `home-assistant-backups`, `uptime-kuma-backups`, `etcd-snapshots`)
- Authentik's PostgreSQL data (5Gi)
- Grafana dashboards and plugin storage (2Gi)
- Garage object data (50Gi), which holds Velero's local backups and Loki's chunks, and its metadata snapshots (1Gi)
- qBittorrent and Gluetun configuration, Recyclarr state and the Pushgateway's persistence

The [restore test](restore-test.md)'s `nfs-restore-test` StorageClass uses the same provisioner, with `Delete` reclaim and `nosharecache`. The shared media library `media-data` is a static NFS volume outside the provisioner.

SQLite-backed application configuration, Prometheus, Loki's write-ahead log, Vault's Raft storage and Garage's metadata use [Proxmox disks](proxmox-csi.md) instead ([ADR-040](../decisions/040-proxmox-csi-volumes.md)).

The provisioner must be running before the monitoring stack, backup services or applications request PVCs. Nothing enforces that. A PVC created first stays Pending until the provisioner appears.

## Upstream Documentation

<https://github.com/kubernetes-sigs/nfs-subdir-external-provisioner>
