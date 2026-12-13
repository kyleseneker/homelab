# Recyclarr

Recyclarr syncs quality profiles, custom formats and naming from the TRaSH Guides to Sonarr and Radarr. It runs as a long-lived server that syncs every 6 hours, serves an HTTP API for its CLI and publishes Prometheus metrics.

## Details

| Property | Value |
|----------|-------|
| Helm chart | `recyclarr` 9.1.0 (official, `oci://ghcr.io/recyclarr/charts/recyclarr`) |
| Image | `ghcr.io/recyclarr/recyclarr` (chart default) |
| Controller type | Deployment (1 replica, `Recreate`) |
| Schedule | `0 */6 * * *` (`server.schedule.cron`) |
| Ports | `7982` HTTP API, `7983` probes and `/metrics` (ServiceMonitor enabled) |
| HTTPRoute | -- (in-cluster API only, no web UI) |
| Namespace | `media` |
| Argo CD app | `recyclarr` |

### Storage

| Volume | Type | Mount Path | Notes |
|--------|------|------------|-------|
| `state` | PVC `recyclarr-state` (`nfs-client`, 256Mi) | `/state` | Sync state and job history; backed up by Velero |
| `data` | emptyDir | `/data` | Downloaded guides and caches; refetched at startup and excluded from backups |
| `tmp` | emptyDir | `/tmp` | Required with read-only root filesystem; excluded from backups |
| `configs` | ConfigMap (`recyclarr-config`) | `/config/configs/` | Quality profile and custom format definitions |
| `settings` | ConfigMap (`recyclarr-settings`, from values) | `/config/settings.yml` | Server schedule and logging |
| `instance-api-keys` | Secret (`recyclarr-secrets`, `secrets.yml` entry) | `/config/secrets.yml` | Sonarr and Radarr API keys |
| `secrets` | Projected Secret (`recyclarr-secrets`, `api-key` entry) | `/secrets/api-key` | Server API key |

### Resources

| | CPU | Memory |
|---|-----|--------|
| Requests | 50m | 256Mi |
| Limits | 1 | 512Mi |

The CPU limit is high because the first guide download has to finish within the 5-minute startup probe.

## Key Configuration

- Environment variables from ConfigMap `media-env` (TZ, PUID, PGID).
- The pod runs as UID 977 and GID 988, the NAS media identity that owns NFS-provisioned directories.
- Configuration is split across files:
    - `recyclarr.yml` (ConfigMap from `k8s/components/recyclarr-config`) defines the quality profiles, custom formats and naming to sync.
    - `secrets.yml` (Secret) holds the Sonarr and Radarr API keys referenced by the config.
    - `settings.yml` (chart values) sets the schedule and turns off log files, since console output already goes to Loki.
- The server reloads `recyclarr.yml` edits within a minute. Changes to `settings.yml`, `media-env` or the mounted secrets need a restart, which Reloader does through the Deployment's `reloader.stakater.com/auto` annotation.
- A configuration error stops the server at startup, and it stays in CrashLoopBackOff until the error is fixed. An invalid edit made while it runs is logged, and it keeps the last valid configuration.
- Sync adopts a configured custom format or profile that already exists in Sonarr or Radarr under the same name.

### Quality Profiles

| Target | Profiles | Naming |
|--------|----------|--------|
| Sonarr | WEB-1080p | TRaSH `default` formats, with renaming on |
| Radarr | HD Bluray + WEB, UHD Bluray + WEB | `jellyfin-tmdb` folder and file formats, with renaming on |

WEB-1080p and HD Bluray + WEB score TRaSH custom formats for unwanted releases, repacks and propers, streaming services, release-group tiers, and bad or obfuscated groups. HD Bluray + WEB also scores movie editions such as IMAX and Criterion. UHD Bluray + WEB scores only unwanted formats and HDR. Every profile resets scores for formats it does not list. The ConfigMap holds the full list of trash IDs.

## Post-Deploy Setup

1. Run `make media-keys-adopt` after Sonarr or Radarr initializes or is restored. ESO reads `sonarr-api-key` and `radarr-api-key` from `homelab/apps/media` and templates `recyclarr-secrets`. Don't create a separate Vault `apps/recyclarr` secret.

2. The server key lives at `homelab/apps/media` as `recyclarr-api-key` (at least 32 characters), and ESO renders it as the `api-key` entry of `recyclarr-secrets`. The server does not start without it. Create it once:

    ```bash
    VAL="$(openssl rand -hex 32)" make vault-put-secret SECRET_PATH=apps/media KEY=recyclarr-api-key
    ```

3. Run a sync and check the result. The CLI in the pod talks to the server in the same pod:

    ```bash
    kubectl -n media exec deploy/recyclarr -- recyclarr sync
    kubectl -n media exec deploy/recyclarr -- recyclarr sync --preview
    ```

## Dependencies

| Dependency | Purpose |
|------------|---------|
| Sonarr | Receives quality profiles, custom formats and naming |
| Radarr | Receives quality profiles, custom formats and naming |

## Upstream

- [https://recyclarr.dev](https://recyclarr.dev)
- [Kubernetes (Helm) guide](https://recyclarr.dev/guide/installation/kubernetes/)
