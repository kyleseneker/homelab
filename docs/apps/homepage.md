# Homepage

Homepage is a dashboard that aggregates all homelab services into a single page with status widgets, quick links, and Kubernetes integration. Its widgets query other services directly, so links and status tiles stay red until those services come up.

## Details

| Property | Value |
|----------|-------|
| Helm chart | `app-template` v5.3.0 ([bjw-s](https://bjw-s-labs.github.io/helm-charts)) |
| Image | `ghcr.io/gethomepage/homepage` |
| Port | 3000 |
| HTTPRoute | `home.seneker.io` |
| Namespace | `media` |
| ArgoCD app | `homepage` |

### Storage

| Volume | Type | Mount Path | Notes |
|--------|------|------------|-------|
| `config` (ConfigMap `homepage-config`) | ConfigMap | `/app/config/` | Contains `services.yaml`, `settings.yaml`, `kubernetes.yaml`, `widgets.yaml`, `bookmarks.yaml` |

All configuration files are mounted read-only from the `homepage-config` ConfigMap.

### Resources

| | CPU | Memory |
|---|-----|--------|
| Requests | 25m | 64Mi |
| Limits | -- | 256Mi |

## Key Configuration

- `HOMEPAGE_ALLOWED_HOSTS`: `home.seneker.io` -- restricts which hostnames the server responds to.
- API keys for service widgets are injected as environment variables from the `homepage-secrets` Secret. These are referenced in the configuration files as `{{HOMEPAGE_VAR_*}}` placeholders. The ExternalSecret reads each key from the Vault path the app itself uses (`apps/media`, `apps/jellyfin`, `apps/seerr`, `apps/unpackerr`), so Homepage has no copy of its own to drift.
- A `homepage` ServiceAccount, with its token mounted, backs the Kubernetes widget. `kubernetes.yaml` sets `mode: cluster` and turns off Ingress discovery, and the network policy allows egress to the API server.

### Dashboard Layout

| Group | Services |
|-------|----------|
| Apps | Jellyfin, Seerr, Home Assistant |
| Media | qBittorrent, Sonarr, Radarr, Prowlarr, Bazarr, Tdarr |
| Observability | Grafana, Prometheus, Alertmanager, Loki, Uptime Kuma, Goldilocks |
| Infrastructure | ArgoCD, Proxmox, Vault, Authentik, Homepage |

### Configuration Files

| File | Purpose |
|------|---------|
| `services.yaml` | Defines service groups and widget configurations |
| `settings.yaml` | Global settings (title, theme, layout) |
| `kubernetes.yaml` | Kubernetes connection for the cluster and node widgets |
| `widgets.yaml` | Top-level info widgets (Kubernetes, search, etc.) |
| `bookmarks.yaml` | External bookmark links |

## Post-Deploy Setup

1. Open `https://home.seneker.io` and verify all service widgets display correctly.
2. If a widget shows an error, check the Homepage logs for the upstream status. A 401 or 403 means the app rejected the key in its Vault path. A timeout means a network policy is blocking the call.

!!! note
    The `homepage-secrets` Secret is marked as `optional: true` in the deployment. Homepage will start without it, but service widgets that require API keys will not function until the secret is created.

## Dependencies

| Dependency | Purpose |
|------------|---------|
| All *arr services | Widget status and statistics |
| Observability stack | Grafana, Prometheus, Alertmanager, Loki widgets |
| Infrastructure services | ArgoCD, Proxmox widgets |
| `homepage-secrets` | API keys for authenticated widget access |
| `homepage` ServiceAccount | Kubernetes cluster widget |

## Upstream

- [https://gethomepage.dev](https://gethomepage.dev)
