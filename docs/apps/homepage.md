# Homepage

Homepage is a dashboard that gathers the homelab's services on one page, with status widgets, links and cluster stats. Its widgets call each app's API in-cluster, so a tile shows an error until its app is up.

## Details

| Property | Value |
|----------|-------|
| Helm chart | `app-template` 5.5.2 ([bjw-s](https://bjw-s-labs.github.io/helm-charts)) |
| Image | `ghcr.io/gethomepage/homepage` |
| Port | 3000 |
| HTTPRoute | `home.seneker.io` |
| Namespace | `media` |
| Argo CD app | `homepage` |

### Storage

| Volume | Type | Mount Path | Notes |
|--------|------|------------|-------|
| `config` | emptyDir | `/app/config` | Writable config directory |
| `config-files` | ConfigMap `homepage-config` | `/app/config/<file>` | `services.yaml`, `settings.yaml`, `kubernetes.yaml`, `widgets.yaml` and `bookmarks.yaml`, each mounted read-only by `subPath` |
| `tmp` | emptyDir | `/tmp` | Needed with the read-only root filesystem |

### Resources

| | CPU | Memory |
|---|-----|--------|
| Requests | 25m | 64Mi |
| Limits | 500m | 256Mi |

## Key Configuration

- `HOMEPAGE_ALLOWED_HOSTS` is `home.seneker.io`, the only hostname the server answers to.
- Widget credentials come from the `homepage-secrets` Secret as environment variables, referenced in `services.yaml` as `{{HOMEPAGE_VAR_*}}` placeholders. The ExternalSecret reads each key from the Vault path the app itself uses (`apps/media`, `apps/jellyfin`, `apps/seerr`, `apps/unpackerr`), so Homepage keeps no copy of its own.
- The `homepage` ServiceAccount, with its token mounted, backs the Kubernetes widget through a read-only ClusterRole. `kubernetes.yaml` sets `mode: cluster` and turns off Ingress discovery. The network policy allows egress to the API server.

### Dashboard Layout

| Group | Services |
|-------|----------|
| Apps | Jellyfin, Seerr, Home Assistant |
| Media | qBittorrent, Sonarr, Radarr, Prowlarr, Bazarr, Tdarr |
| Observability | Grafana, Prometheus, Alertmanager, Loki, Uptime Kuma, Goldilocks |
| Infrastructure | Argo CD, Proxmox, Vault, Authentik, Homepage |

Jellyfin, Seerr and every service in the Media group have widgets. The other entries are links.

### Configuration Files

| File | Purpose |
|------|---------|
| `services.yaml` | Service groups and widget settings |
| `settings.yaml` | Title, theme and layout |
| `kubernetes.yaml` | Cluster connection for the Kubernetes widget |
| `widgets.yaml` | Top-row widgets (Kubernetes, search, date and time) |
| `bookmarks.yaml` | Bookmark links |

## Post-Deploy Setup

1. Open `https://home.seneker.io` and check that every widget loads.
2. If a widget shows an error, check the Homepage logs for the upstream status. A 401 or 403 means the app rejected the key in its Vault path. A timeout means a network policy is blocking the call.

!!! note
    The `homepage-secrets` Secret is `optional: true` in the Deployment. Homepage starts without it, but widgets that need credentials fail until it exists.

## Dependencies

| Dependency | Purpose |
|------------|---------|
| Jellyfin, Seerr, qBittorrent, Sonarr, Radarr, Prowlarr, Bazarr, Tdarr | Widget data |
| `homepage-secrets` | Credentials for the widgets |
| `homepage` ServiceAccount | Kubernetes widget |

## Upstream

- [https://gethomepage.dev](https://gethomepage.dev)
