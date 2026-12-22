# Applications

The media stack runs in the `media` namespace. Arrchitect runs in `arrchitect`, Uptime Kuma in `monitoring` and Home Assistant in `home-automation`. Each app is its own Argo CD Application. Most use the [bjw-s app-template](https://bjw-s-labs.github.io/helm-charts) Helm chart (5.3.0). Seerr, Recyclarr and Arrchitect use their own charts, and Config Backup is plain manifests. Routes go through the Cilium Gateway API with certificates from cert-manager's `letsencrypt-production` issuer.

Authentication is per route. Several administrative UIs sit behind the Authentik proxy outpost, and the rest rely on the app's own login. See [Auth & SSO](../architecture/auth.md) for the route inventory.

## Shared Configuration

Most `media` apps load common environment variables from the `media-env` ConfigMap:

| Variable | Value |
|----------|-------|
| `TZ` | `America/Chicago` |
| `PUID` | `977` |
| `PGID` | `988` |

Apps that start as root and drop to `PUID` set the pod's `fsGroup` to `PGID`, so the kubelet makes their `proxmox-lvm` config volumes writable for that group.

The apps that work with media files share the `media-data` PersistentVolumeClaim, an NFS volume under `/data`. Each mounts only the part it uses ([Storage](../architecture/storage.md#path-mapping-by-application)).

## Data Flow

The diagram below shows how data moves through the stack, from media requests through downloading and processing to playback.

```mermaid
flowchart LR
    Prowlarr -->|"sync indexers"| Sonarr
    Prowlarr -->|"sync indexers"| Radarr
    Seerr -->|"requests"| Sonarr
    Seerr -->|"requests"| Radarr
    Sonarr -->|"send to download"| Downloads["qBittorrent"]
    Radarr -->|"send to download"| Downloads
    Downloads -->|"completed archives"| Unpackerr
    Unpackerr -->|"extracted files"| Media["/data/media"]
    Downloads -->|"completed files"| Media
    Media --> Jellyfin
    Media --> Tdarr
    Bazarr -->|"subtitles"| Media
    Recyclarr -->|"quality profiles"| Sonarr
    Recyclarr -->|"quality profiles"| Radarr
    FlareSolverr -->|"solve captchas"| Prowlarr
    Jellyfin --> Seerr
```

## Application Summary

Renovate keeps image tags current. The manifests under `k8s/clusters/homelabk8s01/apps/` hold the deployed tags.

| Application | Namespace | URL | Description | Image |
|-------------|-----------|-----|-------------|-------|
| [Jellyfin](jellyfin.md) | `media` | `jellyfin.home.seneker.io` | Media server for movies and TV | `lscr.io/linuxserver/jellyfin` |
| [Sonarr](sonarr.md) | `media` | `sonarr.home.seneker.io` | TV series management and automation | `lscr.io/linuxserver/sonarr` |
| [Radarr](radarr.md) | `media` | `radarr.home.seneker.io` | Movie management and automation | `lscr.io/linuxserver/radarr` |
| [Prowlarr](prowlarr.md) | `media` | `prowlarr.home.seneker.io` | Indexer manager | `lscr.io/linuxserver/prowlarr` |
| [Bazarr](bazarr.md) | `media` | `bazarr.home.seneker.io` | Subtitle downloads | `lscr.io/linuxserver/bazarr` |
| [Seerr](seerr.md) | `media` | `seerr.home.seneker.io` | Media requests | `ghcr.io/seerr-team/seerr` |
| [Downloads](downloads.md) | `media` | `qbit.home.seneker.io` | qBittorrent behind a Gluetun VPN sidecar | `qmcgaw/gluetun`, `lscr.io/linuxserver/qbittorrent` |
| [Recyclarr](recyclarr.md) | `media` | -- | Quality profile sync | `ghcr.io/recyclarr/recyclarr` |
| [Tdarr](tdarr.md) | `media` | `tdarr.home.seneker.io` | Library health checks and stream cleanup | `ghcr.io/haveagitgat/tdarr` |
| [Unpackerr](unpackerr.md) | `media` | -- | Extracts compressed downloads | `ghcr.io/unpackerr/unpackerr` |
| [Exportarr](exportarr.md) | `media` | -- | Prometheus exporter for Sonarr, Radarr, Prowlarr and Bazarr | `ghcr.io/onedr0p/exportarr` |
| [FlareSolverr](flaresolverr.md) | `media` | -- | Captcha-solving proxy for Prowlarr indexers | `ghcr.io/flaresolverr/flaresolverr` |
| [Arrchitect](arrchitect.md) | `arrchitect` | -- | Declarative configuration for eight media apps | From the `arrchitect` chart |
| [Config Backup](config-backup.md) | `media` | -- | Nightly SQLite dumps and Tdarr archive staging | `python:3.15-alpine` |
| [Homepage](homepage.md) | `media` | `home.seneker.io` | Service dashboard | `ghcr.io/gethomepage/homepage` |
| [Uptime Kuma](uptime-kuma.md) | `monitoring` | `status.home.seneker.io` | Synthetic monitoring and status page | `louislam/uptime-kuma` |
| [Home Assistant](home-assistant.md) | `home-automation` | `ha.home.seneker.io` | Home automation hub | `ghcr.io/home-operations/home-assistant` |

## Deployment Ordering

Nothing orders the app Applications. See [Infrastructure &rarr; Deployment Ordering](../infrastructure/index.md#deployment-ordering). The `media-prereqs` Application owns the `media` namespace, the shared `media-data` PV and PVC, the `media-env` ConfigMap and the shared credential ExternalSecrets. Apps that target `media` fail and retry until the namespace exists.
