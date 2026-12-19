# Seerr

Seerr handles media requests. It is the merged successor to Jellyseerr and Overseerr. People browse and request movies or shows in its web UI, and Seerr passes the requests to Radarr or Sonarr.

## Details

| Property | Value |
|----------|-------|
| Helm chart | `seerr-chart` 3.11.1 ([seerr-team](https://github.com/seerr-team/seerr), `oci://ghcr.io/seerr-team/seerr/seerr-chart`) |
| Image | `ghcr.io/seerr-team/seerr` (chart default) |
| Port | 80 (Service), 5055 (container) |
| HTTPRoute | `seerr.home.seneker.io`, from `httproute.yml` with the chart's route turned off |
| Namespace | `media` |
| Argo CD app | `seerr` |
| Internal URL | `http://seerr.media.svc.cluster.local:80` |

### Storage

| Volume | Type | Size | Mount Path |
|--------|------|------|------------|
| `config` | PVC `seerr-config` (`proxmox-lvm`) | 5Gi | `/app/config` |

Seerr does not mount the shared `media-data` volume, because it reaches media through the Sonarr, Radarr and Jellyfin APIs.

### Resources

| | CPU | Memory |
|---|-----|--------|
| Requests | 50m | 256Mi |
| Limits | 1000m | 512Mi |

## Key Configuration

- Environment variables from ConfigMap `media-env` (TZ, PUID, PGID).
- `fullnameOverride: seerr` names the Service `seerr`, which the route and the `Seerr` resource use.

### Authentication

Seerr signs people in through Jellyfin. The deployed configuration enables Jellyfin and local login. Jellyfin checks Authentik accounts over LDAP, so people sign in to Seerr with their Authentik username and password on Seerr's own login page. Seerr has no OIDC support, and its route does not go through the proxy outpost.

## Post-Deploy Verification

The `Seerr` resource declares Jellyfin authentication, the application URL and the Sonarr and Radarr connections. It names Sonarr's `WEB-1080p` and Radarr's `HD Bluray + WEB` profiles, so run Recyclarr first. Check the `seerr-api-key` credentials and initial setup, then test a request. See [Arrchitect](arrchitect.md) for configuration ownership and cold-start steps.

## Dependencies

| Dependency | Purpose |
|------------|---------|
| Jellyfin | Sign-in and library status |
| Sonarr | Receives TV requests |
| Radarr | Receives movie requests |

## Upstream

- [https://github.com/seerr-team/seerr](https://github.com/seerr-team/seerr)
