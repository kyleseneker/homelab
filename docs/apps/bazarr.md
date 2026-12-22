# Bazarr

Bazarr downloads subtitles for the media Sonarr and Radarr manage. It watches their libraries and fetches matching subtitles from the configured providers.

## Details

| Property | Value |
|----------|-------|
| Helm chart | `app-template` 5.4.0 ([bjw-s](https://bjw-s-labs.github.io/helm-charts)) |
| Image | `lscr.io/linuxserver/bazarr` |
| Port | 6767 |
| HTTPRoute | `bazarr.home.seneker.io`, through the Authentik outpost |
| Namespace | `media` |
| Argo CD app | `bazarr` |
| Internal URL | `http://bazarr.media.svc.cluster.local:6767` |

### Storage

| Volume | Type | Size | Mount Path |
|--------|------|------|------------|
| `config` | PVC `bazarr-config` (`proxmox-lvm`) | 1Gi | `/config` |
| `data` | PVC (existing `media-data`, `subPath: media`) | -- | `/data/media` |

### Resources

| | CPU | Memory |
|---|-----|--------|
| Requests | 100m | 512Mi |
| Limits | 2000m | 1Gi |

## Key Configuration

- Environment variables from ConfigMap `media-env` (TZ, PUID, PGID).
- `DYNACONF_AUTH__APIKEY` comes from the `bazarr-env` Secret (Vault `apps/media`, `bazarr-api-key`) and overrides the key in `config.yaml`.
- `SONARR_HTTP_TIMEOUT` and `RADARR_HTTP_TIMEOUT` are 300 seconds.
- Liveness, readiness and startup probes are enabled. The startup probe allows 30 failures at 5-second intervals.
- Only the library in the shared `media-data` volume is mounted, so Bazarr can read media files and write subtitles next to them. Velero skips it.

## Post-Deploy Verification

The `Bazarr` resource declares the Sonarr, Radarr and Jellyfin connections, English subtitles and the OpenSubtitles provider. Populate `opensubtitles-credentials` and the Bazarr key in `media-api-keys`, then check that the resource is ready and download a representative subtitle. See [Arrchitect](arrchitect.md) for configuration ownership and cold-start steps.

## Dependencies

| Dependency | Purpose |
|------------|---------|
| Sonarr | TV episode metadata and file paths |
| Radarr | Movie metadata and file paths |
| Jellyfin | Connection to the `Movies` and `TV Shows` libraries |

## Upstream

- [https://www.bazarr.media](https://www.bazarr.media)
