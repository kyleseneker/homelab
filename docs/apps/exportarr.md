# Exportarr

Exportarr exports Prometheus metrics from Sonarr, Radarr, Prowlarr and Bazarr, such as queue depth, library size, missing episodes and download history, for Grafana dashboards and alerting.

## Details

| Property | Value |
|----------|-------|
| Helm chart | `app-template` 5.3.0 ([bjw-s](https://bjw-s-labs.github.io/helm-charts)) |
| Image | `ghcr.io/onedr0p/exportarr` |
| Namespace | `media` |
| HTTPRoute | -- (internal only, scraped by Prometheus) |
| Argo CD app | `exportarr` |

### Exporters

| Controller | Target App | Port | Scrape interval | Internal URL |
|------------|-----------|------|-----------------|--------------|
| sonarr | Sonarr | 9707 | 120s (90s timeout) | `http://exportarr-sonarr.media.svc.cluster.local:9707` |
| radarr | Radarr | 9708 | 120s (90s timeout) | `http://exportarr-radarr.media.svc.cluster.local:9708` |
| prowlarr | Prowlarr | 9709 | 60s | `http://exportarr-prowlarr.media.svc.cluster.local:9709` |
| bazarr | Bazarr | 9710 | 60s | `http://exportarr-bazarr.media.svc.cluster.local:9710` |

Each exporter is its own Deployment (one app-template controller per target app) with its own Service and ServiceMonitor.

### Resources (per exporter)

| | CPU | Memory |
|---|-----|--------|
| Requests | 10m | 32Mi |
| Limits | 100m | 64Mi |

## Key Configuration

- Each exporter reads its target app's API key from the `exportarr-secrets` Secret, which ESO syncs from Vault `apps/media`.
- Probes use `/healthz` on each exporter's port.
- ServiceMonitors scrape `/metrics`. Prometheus discovers them in every namespace because kube-prometheus-stack sets `serviceMonitorSelectorNilUsesHelmValues: false`.
- The app also ships Sonarr and Radarr Grafana dashboards as ConfigMaps in `monitoring`.

## Post-Deploy Setup

1. Copy the running apps' API keys into Vault:

    ```bash
    make media-keys-adopt
    ```

2. Check that the targets are up at `https://prometheus.home.seneker.io/targets`.

## Dependencies

| Dependency | Purpose |
|------------|---------|
| Sonarr, Radarr, Prowlarr, Bazarr | Apps whose APIs are scraped |
| `exportarr-secrets` | API keys for the app APIs |
| kube-prometheus-stack | ServiceMonitor discovery and metrics storage |

## Upstream

- [https://github.com/onedr0p/exportarr](https://github.com/onedr0p/exportarr)
