# Downloads (Gluetun + qBittorrent)

This pod runs qBittorrent behind a Gluetun VPN sidecar. Gluetun is a native sidecar and all containers share one network namespace, so download traffic goes through the Private Internet Access (PIA) tunnel ([ADR-009](../decisions/009-gluetun-vpn-sidecar.md)).

## Details

| Property | Value |
|----------|-------|
| Helm chart | `app-template` 5.4.0 ([bjw-s](https://bjw-s-labs.github.io/helm-charts)) |
| Namespace | `media` |
| Argo CD app | `downloads` |
| HTTPRoute | `qbit.home.seneker.io`, through the Authentik outpost |
| Internal URL | `http://downloads.media.svc.cluster.local:8080` |

### Containers

| Container | Kind | Image | Port | Role |
|-----------|------|-------|------|------|
| `gluetun-servers` | init | `qmcgaw/gluetun` | -- | Refreshes the PIA server list before the tunnel starts |
| `gluetun` | native sidecar | `qmcgaw/gluetun` | -- | VPN tunnel and firewall |
| `seed-webui-password` | init | `busybox` | -- | Writes a first qBittorrent config with the WebUI password hash |
| `qbittorrent` | main | `lscr.io/linuxserver/qbittorrent` | 8080 | Torrent client |
| `port-sync` | main | `busybox` | -- | Sets qBittorrent's listen port to PIA's forwarded port |

### Storage

| Volume | Type | Size | Mount Path | Scope |
|--------|------|------|------------|-------|
| `gluetun-config` | PVC (`nfs-client`) | 256Mi | `/gluetun` | `gluetun-servers` and `gluetun` |
| `gluetun-tmp` | emptyDir | -- | `/tmp/gluetun` | `gluetun`, and `port-sync` read-only |
| `qbit-config` | PVC (`nfs-client`) | 1Gi | `/config` | `seed-webui-password` and `qbittorrent` |
| `data` | PVC (existing `media-data`) | -- | `/data/torrents` | `qbittorrent` (`subPath: torrents`) |

### Resources

| Container | CPU Request | CPU Limit | Memory Request | Memory Limit |
|-----------|-------------|-----------|----------------|--------------|
| `gluetun-servers` | 50m | 500m | 64Mi | 256Mi |
| `gluetun` | 50m | 500m | 128Mi | 256Mi |
| `seed-webui-password` | 10m | 50m | 16Mi | 32Mi |
| `qbittorrent` | 100m | 1000m | 256Mi | 1Gi |
| `port-sync` | 5m | 500m | 8Mi | 32Mi |

## Pod Architecture

Gluetun runs in `initContainers` with `restartPolicy: Always`. Kubernetes starts qBittorrent only after Gluetun's startup probe passes. The sidecar keeps running beside the client, and its firewall handles tunnel failures.

```mermaid
flowchart TB
    subgraph pod["Pod: downloads"]
        direction TB
        subgraph netns["Shared Network Namespace"]
            gluetun["Gluetun\n(VPN tunnel)"]
            qbit["qBittorrent\n:8080"]
            portsync["port-sync"]
        end
    end

    vpn["PIA VPN\n(CA Montreal)"] <-->|"OpenVPN"| gluetun
    qbit -->|"traffic via tunnel"| gluetun
    portsync -->|"listen port"| qbit
    gateway["Cilium Gateway"] -->|"qbit.home.seneker.io"| netns
```

## Key Configuration

### Gluetun

- `VPN_SERVICE_PROVIDER`: `private internet access`
- `SERVER_REGIONS`: `CA Montreal`
- `UPDATER_PERIOD`: `24h`
- `VPN_PORT_FORWARDING`: `on` (PIA assigns the torrent listening port)
- `FIREWALL_INPUT_PORTS`: `8080` (lets the gateway reach the qBittorrent UI)
- `DOT`: `off`
- Requires the `NET_ADMIN` capability to create the tunnel.
- The OpenVPN username and password come from ExternalSecret `vpn-credentials` (Vault `apps/vpn`).
- The liveness probe runs `/gluetun-entrypoint healthcheck` every 60 seconds after a 60-second delay.
- The startup probe allows 60 failures at 5-second intervals (5 minutes).
- PIA rotates server addresses, and Gluetun can refresh its list only through a working tunnel. `gluetun-servers` refreshes the list first and falls back to the stored list if the refresh fails.

### qBittorrent

- `WEBUI_PORT`: `8080`
- Environment variables from ConfigMap `media-env` (TZ, PUID, PGID).
- Startup waits for Gluetun's startup probe.

### Port Sync

Gluetun's port-forwarding hooks fire before qBittorrent starts, so `port-sync` polls instead. Every 60 seconds it reads the forwarded port from `/tmp/gluetun/forwarded_port`. If qBittorrent's listen port or interface differs, it sets the port, binds qBittorrent to `tun0`, and turns DHT off and on, since a rebind leaves DHT without nodes. It calls the WebUI API from localhost, which is why the `QBittorrent` resource sets `bypassLocalAuth: true`.

### Pod Security

```yaml
defaultPodOptions:
  securityContext:
    sysctls:
      - name: net.ipv4.conf.all.src_valid_mark
        value: "1"
```

VPN routing needs this sysctl.

## Post-Deploy Verification

`seed-webui-password` writes a new qBittorrent config from the PBKDF2 hash in `qbittorrent-credentials`. It never overwrites an existing config. The Secret's password comes from Vault `apps/unpackerr` (`UN_QBIT_0_PASSWORD`) and its hash from `apps/qbittorrent` (`webui-password-pbkdf2`), with the username fixed at `admin`. Rotate the password and hash together. Don't rely on a temporary password printed in the logs.

The `QBittorrent` resource manages categories, save paths, seeding limits and authentication preferences. Sonarr, Radarr, Unpackerr, Homepage and the operator log in with that password, and subnet authentication bypass is off. The web route goes through the Authentik outpost, and qBittorrent keeps its own login.

Check that the resource is ready, a download-client connection test passes, the client's external address is the VPN address, and the `port-sync` logs show the listen port set on `tun0`.

## Dependencies

| Dependency | Purpose |
|------------|---------|
| Sonarr | Sends TV downloads to qBittorrent |
| Radarr | Sends movie downloads to qBittorrent |
| Unpackerr | Extracts archives from completed downloads |
| VPN credentials | ExternalSecret `vpn-credentials` in the `media` namespace |

## Upstream

- Gluetun: [https://github.com/qdm12/gluetun](https://github.com/qdm12/gluetun)
- qBittorrent: [https://www.qbittorrent.org](https://www.qbittorrent.org)
