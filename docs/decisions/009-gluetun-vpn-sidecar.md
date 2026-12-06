# ADR-009: Gluetun VPN Sidecar for Downloads

## Status

Accepted

## Context

The download client (qBittorrent) must route all traffic through a VPN to protect privacy. The VPN solution must enforce a kill-switch (no traffic leaks if the tunnel drops) and coexist with the cluster's Cilium networking and network policies.

## Decision

Run Gluetun as a Kubernetes native sidecar (`initContainer` with `restartPolicy: Always`) in the same pod as qBittorrent. Its startup probe gates the torrent client. Gluetun establishes an OpenVPN tunnel to Private Internet Access (PIA), and qBittorrent shares Gluetun's network namespace so all its traffic is encapsulated. A CiliumNetworkPolicy in the app's `networkpolicy.yml` grants the VPN pod unrestricted world egress while other media pods receive the internal and HTTPS egress declared for them.

## Alternatives Considered

- **Cilium egress gateway**: Route traffic from labeled pods through a dedicated gateway node with a VPN tunnel. Cleaner separation but significantly more complex to set up, requires a dedicated egress node, and Cilium's egress gateway feature is still maturing.
- **VPN at the router/firewall level**: Route all traffic from specific VMs through a VPN. Simpler network config, but too broad. It would send traffic for every pod on that node through the VPN, not just the download client.
- **Standalone VPN pod with proxy**: Run Gluetun separately and configure qBittorrent to use it as a SOCKS/HTTP proxy. Adds network hops and proxy configuration complexity. Proxy misconfiguration could leak traffic.
- **No VPN**: Not acceptable for torrent traffic.

## Rationale

- **Kill-switch by design**: Gluetun's firewall blocks non-tunnel download traffic, while its startup probe prevents qBittorrent from starting before the VPN is ready. Explicit firewall exceptions allow the required local API and health-check traffic.
- **Shared network namespace**: The sidecar pattern means qBittorrent doesn't need any VPN configuration. It sees Gluetun's network as its own. Whenever the tunnel comes up, Gluetun's port-forwarding command sets qBittorrent's listening port to the port PIA forwards, through qBittorrent's API on localhost, which skips the login (`bypassLocalAuth`). It then restarts qBittorrent's DHT, which loses its nodes whenever the listening port is rebound.
- **Network policy isolation**: The `downloads` CiliumNetworkPolicy selectively allows world egress only for the VPN pod. Other media pods (Sonarr, Radarr) are limited to DNS, intra-namespace, HTTPS, and NFS.
- **Simplicity**: One pod, one VPN tunnel, one download client. No proxy chains or gateway nodes to manage.
- **Health checks**: Gluetun exposes a health endpoint via its control server. qBittorrent's container startup depends on Gluetun readiness, preventing traffic before the tunnel is up.

## Consequences

- The `NET_ADMIN` capability is required for Gluetun to create the tunnel interface. This is an exception to the default security posture.
- PIA credentials are stored in Vault and synced via ExternalSecret. If the VPN provider is changed, both the secret and Gluetun environment variables must be updated.
- VPN tunnel failures make the download client completely unavailable (by design). Monitoring relies on Gluetun's health check and pod restart behavior.
