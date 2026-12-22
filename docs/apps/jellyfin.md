# Jellyfin

Jellyfin is the media server for movies and TV. It serves client apps and a web UI, and transcodes on the Intel GPU through QuickSync.

## Details

| Property | Value |
|----------|-------|
| Helm chart | `app-template` 5.4.0 ([bjw-s](https://bjw-s-labs.github.io/helm-charts)) |
| Image | `lscr.io/linuxserver/jellyfin` |
| Port | 8096 |
| Service type | ClusterIP |
| HTTPRoute | `jellyfin.home.seneker.io` |
| Namespace | `media` |
| Argo CD app | `jellyfin` |
| Internal URL | `http://jellyfin.media.svc.cluster.local:8096` |

### Storage

| Volume | Type | Size | Mount Path | Notes |
|--------|------|------|------------|-------|
| `config` | PVC `jellyfin-config` (`proxmox-lvm`) | 5Gi | `/config` | Jellyfin configuration and metadata |
| `media` | PVC (existing `media-data`) | -- | `/data/media` | Shared media library, read-only (`subPath: media`). Delete titles in Sonarr or Radarr; Jellyfin cannot |
| `dri` | hostPath | -- | `/dev/dri` | Intel GPU device for hardware transcoding |

Velero skips `media` and `dri`.

### Resources

| | CPU | Memory |
|---|-----|--------|
| Requests | 200m | 512Mi |
| Limits | 2000m | 4Gi |

GPU limit: `gpu.intel.com/i915: 1`. `nodeSelector`: `gpu: intel`.

## Key Configuration

- Environment variables from ConfigMap `media-env` (TZ, PUID, PGID).
- Clients reach Jellyfin only through the Gateway at `jellyfin.home.seneker.io`, which has a publicly trusted certificate. The route goes straight to the Jellyfin Service.
- The startup probe allows 30 failures at 10-second intervals (5 minutes) for library scanning on first boot.

## Authentication

People sign in with their Authentik account. Every client keeps Jellyfin's own username and password screen. The LDAP Authentication plugin checks the credentials against the [Authentik LDAP outpost](../infrastructure/authentik.md#ldap-outpost) and creates the Jellyfin user on first sign-in. Membership of `Jellyfin Users` grants access, and members who are also in `authentik Admins` become administrators. To add a person, add their Authentik account to `Jellyfin Users`.

The local administrator in `jellyfin-credentials` does not use LDAP. Arrchitect signs in with it, and it is the emergency login while Authentik is down. Its username must not match any Authentik username.

Arrchitect does not manage plugins. Install the plugin by hand from **Dashboard → Plugins → Catalog → LDAP Authentication**, configure it, then restart Jellyfin. The catalog picks the release built for the running Jellyfin version. The configuration lives on the `config` PVC.

| Setting | Value |
|---------|-------|
| LDAP Server / Port | `authentik-ldap.auth.svc.cluster.local` / `389` |
| Secure LDAP, StartTLS | Off |
| LDAP Bind User | `cn=jellyfin-ldap-bind,ou=users,dc=home,dc=seneker,dc=io` |
| LDAP Bind User Password | Vault `infrastructure/authentik-ldap` `jellyfin-bind-password` |
| LDAP Base DN for searches | `dc=home,dc=seneker,dc=io` |
| LDAP Search Filter | `(&(objectClass=user)(memberOf=cn=Jellyfin Users,ou=groups,dc=home,dc=seneker,dc=io))` |
| LDAP Search Attributes | `uid, cn, mail, displayName` |
| LDAP Uid Attribute / Username Attribute | `uid` / `cn` |
| LDAP Admin Base DN | `dc=home,dc=seneker,dc=io` |
| LDAP Admin Filter | `(&(memberOf=cn=Jellyfin Users,ou=groups,dc=home,dc=seneker,dc=io)(memberOf=cn=authentik Admins,ou=groups,dc=home,dc=seneker,dc=io))` |
| Enable User Creation | On |
| Allow Password Change | Off |
| Library Access | Enable access to all libraries |

Use the plugin's server and filter test buttons before saving. To rotate the bind password, update it in Vault and then in the plugin settings.

## Library Refresh

Jellyfin's own folder watching does not work over NFS, because inotify events do not cross the mount. Sonarr and Radarr each hold a Jellyfin notification with `updateLibrary` enabled, so an import tells Jellyfin to refresh instead of waiting for a scheduled scan. Arrchitect reconciles both notifications.

## Post-Deploy Verification

The `Jellyfin` resource declares the administrator credentials, the `Movies` and `TV Shows` libraries and the QSV encoding settings. Populate `jellyfin-credentials`, check that the resource is ready and the administrator can log in, then test a hardware-transcoded playback. Music is not a declared library. See [Arrchitect](arrchitect.md) for configuration ownership and cold-start steps.

## Dependencies

| Dependency | Purpose |
|------------|---------|
| Authentik LDAP outpost | Checks sign-ins for Authentik accounts |
| Sonarr / Radarr / Downloads | Provide media files in `/data/media` |
| Seerr | Signs people in through Jellyfin and reads library status |
| Tdarr | Checks and processes files in `/data/media` |

## Upstream

- [https://jellyfin.org](https://jellyfin.org)
