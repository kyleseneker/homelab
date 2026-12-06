# FlareSolverr

FlareSolverr is a proxy that solves Cloudflare and DDoS-GUARD challenges with a headless Chromium. Prowlarr uses it as an indexer proxy, so protected trackers can be queried without manual steps.

## Details

| Property | Value |
|----------|-------|
| Helm chart | `app-template` 5.3.0 ([bjw-s](https://bjw-s-labs.github.io/helm-charts)) |
| Image | `ghcr.io/flaresolverr/flaresolverr` |
| Port | 8191 |
| HTTPRoute | -- (internal only) |
| Namespace | `media` |
| Argo CD app | `flaresolverr` |
| Internal URL | `http://flaresolverr.media.svc.cluster.local:8191` |

### Resources

| | CPU | Memory |
|---|-----|--------|
| Requests | 100m | 256Mi |
| Limits | 500m | 2Gi |

## Key Configuration

- Environment variables from ConfigMap `media-env`.
- `LOG_LEVEL` is `info` (options: `debug`, `info`, `warn`, `error`).
- Stateless, with no persistent storage.
- No route. Only Prowlarr calls it, through in-cluster Service DNS.
- Liveness, readiness and startup probes are enabled.

## Prowlarr Connection

FlareSolverr itself needs no configuration. The `Prowlarr` resource declares a FlareSolverr proxy at the internal URL above with a 60-second request timeout, tagged `flaresolverr`. Indexers with that tag (1337x and ThePirateBay) send their requests through it. To route another indexer through FlareSolverr, add the tag to it in `apps/media/media-config/prowlarr.yml`.

## Dependencies

| Dependency | Purpose |
|------------|---------|
| Prowlarr | Sends challenge-protected requests through FlareSolverr |

## Upstream

- [https://github.com/FlareSolverr/FlareSolverr](https://github.com/FlareSolverr/FlareSolverr)
