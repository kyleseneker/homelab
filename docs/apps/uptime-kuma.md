# Uptime Kuma

Uptime Kuma runs synthetic HTTP, TCP and DNS checks against services and serves a status page. It checks from inside the cluster, alongside the Prometheus metrics.

## Details

| Property | Value |
|----------|-------|
| Helm chart | `app-template` 5.5.2 ([bjw-s](https://bjw-s-labs.github.io/helm-charts)) |
| Image | `louislam/uptime-kuma` |
| Port | 3001 |
| HTTPRoute | `status.home.seneker.io` |
| Namespace | `monitoring` |
| Argo CD app | `uptime-kuma` |
| Internal URL | `http://uptime-kuma.monitoring.svc.cluster.local:3001` |

### Storage

| Volume | Type | Size | Mount Path |
|--------|------|------|------------|
| `data` | PVC `uptime-kuma-data` (`proxmox-lvm`) | 1Gi | `/app/data` |
| `tmp` | emptyDir | -- | `/tmp` |

### Resources

| | CPU | Memory |
|---|-----|--------|
| Requests | 25m | 128Mi |
| Limits | 500m | 256Mi |

## Key Configuration

- `UPTIME_KUMA_DB_TYPE` is `sqlite`. The database lives on the `proxmox-lvm` PVC.
- `TZ` is `America/Chicago`, set directly since `media-env` is in another namespace.
- `NODE_TLS_REJECT_UNAUTHORIZED` is `0`, so HTTPS checks do not validate certificates. The Blackbox probes cover routes and TLS.
- Runs as UID 1000 with a read-only root filesystem. Egress is limited to the cluster.
- The route goes straight to Uptime Kuma, with no edge authentication. Its own login protects the admin UI.
- The startup probe allows 30 failures at 5-second intervals for initial database setup.

## Backups

The `uptime-kuma-backup` CronJob runs at 01:40 UTC. It dumps the SQLite databases, `kuma.db` included, through the online backup API to the `uptime-kuma-backups` PVC (`nfs-client`, 1Gi), and `uptime-kuma-backup-holder` keeps that volume mounted for Velero. It works like [Config Backup](config-backup.md).

| Alert | Fires when |
|-------|-----------|
| `UptimeKumaBackupStale` | No successful dump in 36 hours, or none ever reported |
| `UptimeKumaBackupVolumeUnmounted` | The holder has had no available replica for 30 minutes |

## Post-Deploy Setup

1. Open `https://status.home.seneker.io` and create the admin account. Confirm which status pages are public.
2. Add an HTTP monitor for each external URL in [Service URLs](../reference/service-urls.md).

## Dependencies

| Dependency | Purpose |
|------------|---------|
| Cilium Gateway | HTTPRoute routing |
| cert-manager | TLS certificate |

## Upstream

- [https://github.com/louislam/uptime-kuma](https://github.com/louislam/uptime-kuma)
