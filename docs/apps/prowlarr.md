# Prowlarr

Prowlarr manages indexers for the PVR apps. Trackers are added once in Prowlarr and sync to Sonarr and Radarr.

## Details

| Property | Value |
|----------|-------|
| Helm chart | `app-template` 5.4.0 ([bjw-s](https://bjw-s-labs.github.io/helm-charts)) |
| Image | `lscr.io/linuxserver/prowlarr` |
| Port | 9696 |
| HTTPRoute | `prowlarr.home.seneker.io`, through the Authentik outpost |
| Namespace | `media` |
| Argo CD app | `prowlarr` |
| Internal URL | `http://prowlarr.media.svc.cluster.local:9696` |

### Storage

| Volume | Type | Size | Mount Path |
|--------|------|------|------------|
| `config` | PVC `prowlarr-config` (`proxmox-lvm`) | 1Gi | `/config` |

Prowlarr does not mount the shared `media-data` volume, because it never touches media files.

### Resources

| | CPU | Memory |
|---|-----|--------|
| Requests | 50m | 128Mi |
| Limits | 1000m | 512Mi |

## Key Configuration

- Environment variables from ConfigMap `media-env` (TZ, PUID, PGID).
- `PROWLARR__AUTH__METHOD` is `External`, so Prowlarr leaves browser login to the Authentik outpost.
- `PROWLARR__AUTH__APIKEY` comes from the `prowlarr-env` Secret (Vault `apps/media`, `prowlarr-api-key`).
- Liveness, readiness and startup probes are enabled.

## Post-Deploy Verification

The `Prowlarr` resource owns the indexers, the Sonarr and Radarr app sync and the FlareSolverr proxy. Run `make media-keys-adopt`, then check the indexer tests and app sync. Make lasting setting changes in the resource. See [Arrchitect](arrchitect.md) for configuration ownership and cold-start steps.

## Dependencies

| Dependency | Purpose |
|------------|---------|
| Sonarr | Receives synced indexers for TV searches |
| Radarr | Receives synced indexers for movie searches |
| FlareSolverr | Solves Cloudflare challenges for protected indexers |

## Upstream

- [https://prowlarr.com](https://prowlarr.com)
