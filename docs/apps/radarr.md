# Radarr

Radarr automates movies. It watches for releases, searches indexers and sends downloads to the download client, then files completed downloads into the media library.

## Details

| Property | Value |
|----------|-------|
| Helm chart | `app-template` 5.4.0 ([bjw-s](https://bjw-s-labs.github.io/helm-charts)) |
| Image | `lscr.io/linuxserver/radarr` |
| Port | 7878 |
| HTTPRoute | `radarr.home.seneker.io`, through the Authentik outpost |
| Namespace | `media` |
| Argo CD app | `radarr` |
| Internal URL | `http://radarr.media.svc.cluster.local:7878` |

### Storage

| Volume | Type | Size | Mount Path |
|--------|------|------|------------|
| `config` | PVC `radarr-config` (`proxmox-lvm`) | 5Gi | `/config` |
| `data` | PVC (existing `media-data`) | -- | `/data` |

Velero skips `data`.

### Resources

| | CPU | Memory |
|---|-----|--------|
| Requests | 250m | 512Mi |
| Limits | 500m | 1Gi |

## Key Configuration

- Environment variables from ConfigMap `media-env` (TZ, PUID, PGID).
- `RADARR__AUTH__METHOD` is `External`, so Radarr leaves browser login to the Authentik outpost.
- `RADARR__AUTH__APIKEY` comes from the `radarr-env` Secret (Vault `apps/media`, `radarr-api-key`).
- Liveness, readiness and startup probes call `/ping`. The startup probe allows 30 failures at 5-second intervals.

## Post-Deploy Verification

The `Radarr` resource owns the `/data/media/movies` root folder, completed download handling and the Jellyfin notification. `RadarrDownloadClient` owns the qBittorrent client in the `movies` category. Recyclarr owns quality profiles. Run `make media-keys-adopt`, then check that both resources are ready and a test import works. See [Arrchitect](arrchitect.md) for configuration ownership and cold-start steps.

## Dependencies

| Dependency | Purpose |
|------------|---------|
| Prowlarr | Syncs indexers to Radarr |
| qBittorrent | Download client |
| Recyclarr | Pushes quality profiles and custom formats |
| Bazarr | Fetches subtitles for downloaded movies |
| Seerr | Sends movie requests to Radarr |

## Upstream

- [https://radarr.video](https://radarr.video)
