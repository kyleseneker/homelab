# Sonarr

Sonarr automates TV series. It watches for new episodes, searches indexers and sends downloads to the download client, then files completed downloads into the media library.

## Details

| Property | Value |
|----------|-------|
| Helm chart | `app-template` 5.4.0 ([bjw-s](https://bjw-s-labs.github.io/helm-charts)) |
| Image | `lscr.io/linuxserver/sonarr` |
| Port | 8989 |
| HTTPRoute | `sonarr.home.seneker.io`, through the Authentik outpost |
| Namespace | `media` |
| Argo CD app | `sonarr` |
| Internal URL | `http://sonarr.media.svc.cluster.local:8989` |

### Storage

| Volume | Type | Size | Mount Path |
|--------|------|------|------------|
| `config` | PVC `sonarr-config` (`proxmox-lvm`) | 5Gi | `/config` |
| `data` | PVC (existing `media-data`) | -- | `/data` |

Velero skips `data`.

### Resources

| | CPU | Memory |
|---|-----|--------|
| Requests | 250m | 512Mi |
| Limits | 500m | 1Gi |

## Key Configuration

- Environment variables from ConfigMap `media-env` (TZ, PUID, PGID).
- `SONARR__AUTH__METHOD` is `External`, so Sonarr leaves browser login to the Authentik outpost.
- `SONARR__AUTH__APIKEY` comes from the `sonarr-env` Secret (Vault `apps/media`, `sonarr-api-key`).
- Liveness, readiness and startup probes call `/ping`. The startup probe allows 30 failures at 5-second intervals.

## Post-Deploy Verification

The `Sonarr` resource owns the `/data/media/tv` root folder, completed download handling and the Jellyfin notification. `SonarrDownloadClient` owns the qBittorrent client in the `tv` category. Recyclarr owns quality profiles. Run `make media-keys-adopt`, then check that both resources are ready and a test import works. See [Arrchitect](arrchitect.md) for configuration ownership and cold-start steps.

## Dependencies

| Dependency | Purpose |
|------------|---------|
| Prowlarr | Syncs indexers to Sonarr |
| qBittorrent | Download client |
| Recyclarr | Pushes quality profiles and custom formats |
| Bazarr | Fetches subtitles for downloaded episodes |
| Seerr | Sends TV requests to Sonarr |

## Upstream

- [https://sonarr.tv](https://sonarr.tv)
