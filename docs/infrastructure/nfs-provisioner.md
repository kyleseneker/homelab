# NFS Provisioner

The NFS Provisioner dynamically creates PersistentVolumes backed by an NFS share, providing the default storage class for the cluster.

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
    - Path pattern: `${.PVC.namespace}-${.PVC.name}` (directories on the NFS share are named predictably by namespace and PVC name)

## Cluster Integration

`nfs-client` is the default StorageClass, so any PVC without an explicit `storageClassName` is fulfilled by this provisioner. It is used extensively across the cluster:

- Backup staging and dump volumes (`config-backups`, `authentik-backups`, `home-assistant-backups`, `uptime-kuma-backups`, `etcd-snapshots`)
- Authentik's PostgreSQL data (5Gi)
- Grafana dashboards and plugin storage (2Gi)
- Garage object data (50Gi), which holds Velero's local backups and Loki's chunks, and its metadata snapshots (1Gi)
- qBittorrent and Gluetun configuration, Recyclarr state and the Pushgateway's persistence

SQLite-backed application configuration, Prometheus, Loki's write-ahead log, Vault's Raft storage and Garage's metadata use `local-path` instead ([ADR-006](../decisions/006-nfs-local-path-storage.md)).

The provisioner must be running before the monitoring stack, backup services, or applications request PVCs. Nothing enforces that -- a PVC created first simply stays Pending until the provisioner appears.

## Upstream Documentation

<https://github.com/kubernetes-sigs/nfs-subdir-external-provisioner>
