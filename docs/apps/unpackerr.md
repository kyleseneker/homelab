# Unpackerr

Unpackerr watches for completed downloads that contain archives (rar, zip and so on) and extracts them. It then tells Sonarr and Radarr, so they can import the files into the media library.

## Details

| Property | Value |
|----------|-------|
| Helm chart | `app-template` 5.4.0 ([bjw-s](https://bjw-s-labs.github.io/helm-charts)) |
| Image | `ghcr.io/unpackerr/unpackerr` |
| Port | 5656 (health and metrics only) |
| HTTPRoute | -- (internal only) |
| Namespace | `media` |
| Argo CD app | `unpackerr` |
| Internal URL | `http://unpackerr.media.svc.cluster.local:5656` |

### Storage

| Volume | Type | Size | Mount Path |
|--------|------|------|------------|
| `data` | PVC (existing `media-data`, `subPath: torrents`) | -- | `/data/torrents` |
| `tmp` | emptyDir | -- | `/tmp` |

Velero skips `data`.

### Resources

| | CPU | Memory |
|---|-----|--------|
| Requests | 50m | 128Mi |
| Limits | 200m | 256Mi |

## Key Configuration

- Environment variables from ConfigMap `media-env`.
- All configuration is environment variables, with no config file.
- Watches `/data/torrents` for Sonarr and Radarr, and connects to Sonarr, Radarr and qBittorrent through in-cluster Service DNS.
- Runs as UID 977 and GID 988 with a read-only root filesystem.
- API keys and the qBittorrent password come from the `unpackerr-secrets` Secret, synced by ESO.
- `UN_WEBSERVER_METRICS` is `true`, so Prometheus metrics are served on port 5656.
- Liveness, readiness and startup probes are enabled.

## Post-Deploy Setup

1. `unpackerr-secrets` reads these keys from Vault:

    | Secret Key | Vault path and key |
    |------------|--------------------|
    | `UN_SONARR_0_API_KEY` | `apps/media`, `sonarr-api-key` |
    | `UN_RADARR_0_API_KEY` | `apps/media`, `radarr-api-key` |
    | `UN_QBIT_0_PASSWORD` | `apps/unpackerr`, `UN_QBIT_0_PASSWORD` |

2. `make media-keys-adopt` fills the Sonarr and Radarr keys. The qBittorrent password at `apps/unpackerr` is the WebUI password that `qbittorrent-credentials` and Homepage also read. Set it with the helper, and update the PBKDF2 hash in `apps/qbittorrent` to match (see [Downloads](downloads.md#post-deploy-verification)):

    ```bash
    make vault-put-secret SECRET_PATH=apps/unpackerr KEY=UN_QBIT_0_PASSWORD
    ```

3. Check the logs for successful connections to Sonarr, Radarr and qBittorrent:

    ```bash
    kubectl logs -n media -l app.kubernetes.io/instance=unpackerr
    ```

## Dependencies

| Dependency | Purpose |
|------------|---------|
| Sonarr | Notified after TV archives are extracted |
| Radarr | Notified after movie archives are extracted |
| qBittorrent | Watched for completed downloads |
| `unpackerr-secrets` | API keys and the qBittorrent password |

## Upstream

- [https://unpackerr.zip](https://unpackerr.zip)
