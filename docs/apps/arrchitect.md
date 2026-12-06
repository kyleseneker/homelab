# Arrchitect

Arrchitect reconciles the configuration of eight media apps from Git through their APIs. It manages root folders, download clients, indexers, libraries, request integration, subtitles and transcode flows. Each app's database still holds users, history and other state the custom resources do not model. [ADR-018](../decisions/018-arr-configuration-as-code.md) records the decision.

## Details

| Property | Value |
|----------|-------|
| Helm chart | `arrchitect` 0.11.1 (`oci://ghcr.io/kyleseneker/charts`) |
| Namespace | `arrchitect`, Pod Security `restricted` |
| Argo CD apps | `arrchitect` (operator), `media-config` (custom resources) |
| Watched namespace | `media` |
| API group | `arrchitect.dev/v1alpha1` |

The `arrchitect` Application's `values.yml` turns on only the eight apps below, so the chart installs only their CRDs, RBAC and controllers. It also enables metrics, a ServiceMonitor and the chart's PrometheusRule (`ArrchitectResourceNotReady`, `ArrchitectDriftNeverSettles`, `ArrchitectDown`).

The operator's network policy admits Prometheus and allows egress to the API server and the eight apps' ports. `media-allow-arrchitect` admits it into `media`.

| Custom resource | File in `apps/media/media-config/` |
|-----------------|------------------------------------|
| `Sonarr`, `SonarrDownloadClient` | `sonarr.yml` |
| `Radarr`, `RadarrDownloadClient` | `radarr.yml` |
| `Prowlarr` | `prowlarr.yml` |
| `QBittorrent` | `qbittorrent.yml` |
| `Jellyfin` | `jellyfin.yml` |
| `Seerr` | `seerr.yml` |
| `Bazarr` | `bazarr.yml` |
| `Tdarr` | `tdarr.yml` |

`kubectl -n media get arrchitect` lists every resource with its `Ready` condition and reason.

## Ownership and reconciliation

Each app's resource declares its Service URL, credential Secret references, `intervalSeconds` and `deletionPolicy: orphan`. The `SonarrDownloadClient` and `RadarrDownloadClient` resources name their app and also set `deletionPolicy: orphan`. Deleting a resource leaves the app's settings in place. Every resource uses the default drift policy.

Prowlarr owns indexer sync to Sonarr and Radarr. Recyclarr owns quality profiles, custom formats and naming. Don't manage the same settings through a second controller or by hand.

Reconciliation needs reachable app APIs and valid credentials. When it fails, check the resource's status and the operator logs for errors such as HTTP 401. `make media-keys-adopt` copies the Sonarr, Radarr, Prowlarr and Bazarr API keys from the running apps into Vault at `homelab/apps/media`, and ESO syncs them into `media-api-keys`. Jellyfin, qBittorrent, Seerr, Tdarr and the OpenSubtitles provider have their own Secrets. qBittorrent requires a login from pods too.

## Cold start

Generated API keys, initial account setup and restored databases must agree with Vault. Run `make media-keys-adopt` after an app initializes or is restored, then check that every resource becomes ready.

Seerr names Sonarr's `WEB-1080p` and Radarr's `HD Bluray + WEB` profiles. The operator looks each name up through the app's quality-profile API before it writes the connection, so run Recyclarr first. A missing or ambiguous name, or an API failure, leaves the existing connection alone and reports a reconciliation failure.

Prowlarr indexers select the built-in `Standard` sync profile by name, so a rebuilt Prowlarr resolves its current ID. A missing or renamed profile blocks indexer writes and reports a reconciliation failure. Bazarr's `English` language profile is declared by ID (`profileId: 1`), so check it after a clean rebuild.

Before enabling a new Tdarr flow or changing deletion or replacement behavior, check the library flags and test on a copied file.

## Upgrades

Renovate tracks the chart by version. The chart installs and upgrades the CRDs for the apps it runs, so Argo applies CRD changes with the chart. CI validates the custom resources against the pinned chart's CRDs. Check the release notes for field changes before bumping the version.

## Upstream

[Arrchitect](https://github.com/kyleseneker/arrchitect)
