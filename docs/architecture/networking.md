# Networking

The Kubernetes networking stack from client to pod: load balancing, gateway routing, TLS, network policies and the VPN sidecar. [Network Infrastructure](network-infrastructure.md) covers the physical network, VLANs, firewall and DNS.

## Network Architecture

```mermaid
flowchart TD
    client["Client Browser"] -->|"HTTPS request\n*.home.seneker.io"| dns["UniFi DNS"]
    dns --> ciliumVIP["Cilium L2 VIP\n192.168.10.200-250"]
    ciliumVIP --> gateway["Cilium Gateway\n(homelab-gateway)"]
    gateway -->|"TLS termination"| certManager["cert-manager\n(letsencrypt-production)"]
    gateway -->|"Route by hostname\n(HTTPRoute)"| appSvc["Application Service"]
    appSvc --> appPod["Application Pod"]
```

## Cilium Gateway API

Cilium serves as both the CNI and the gateway controller. [Multus](../infrastructure/multus.md) wraps it as each pod's CNI so selected pods can also get an interface on the IoT VLAN; Cilium stays every pod's default network and manages only `eth0`. The `homelab-gateway` Gateway accepts HTTPS on port 443 through two listeners:

| Listener | Hostnames | Certificate |
|----------|-----------|-------------|
| `https-home` | `*.home.seneker.io` | `home-gateway-tls`, from Let's Encrypt |
| `https-home-root` | `home.seneker.io`, which serves Homepage | `home-gateway-tls` |

A wildcard listener does not match the bare `home.seneker.io`, so it has its own listener. Services use their `home.seneker.io` names, which every device trusts without extra setup. Each application binds an HTTPRoute to a listener and routes by hostname. The HTTP listeners on port 80 only redirect to HTTPS. [Cilium Gateway](../infrastructure/cilium-gateway.md) has the resources and a route example.

## Cilium L2 Announcements

Cilium allocates LoadBalancer IPs from `homelab-pool` (`192.168.10.200` to `192.168.10.250`) and announces them in Layer 2 mode, answering ARP requests on each node's primary NIC. The Gateway holds 192.168.10.201 for HTTP and HTTPS.

!!! note "L2 Limitations"
    In L2 mode, all traffic for a given VIP is handled by a single node (the current ARP responder). Failover occurs when the node becomes unavailable, at which point another node takes over the VIP.

## Gateway Certificate

`gateway/certificates.yml` declares the gateway certificate explicitly. See [cert-manager](../infrastructure/cert-manager.md) for the issuers.

**`home-gateway-tls`** covers `*.home.seneker.io` and `home.seneker.io`, because a wildcard does not match the bare name. The `letsencrypt-production` ClusterIssuer obtains it with an ACME DNS-01 challenge in Route 53. cert-manager's AWS credentials can change only the `_acme-challenge.home.seneker.io` TXT record, so the public zone never holds a service address.

## DNS

Service names resolve only on the home network and the VPN, through a UniFi wildcard record that points at the Gateway's address. A new route needs no DNS change. See [Network Infrastructure](network-infrastructure.md#dns) for the records and [Service URLs](../reference/service-urls.md) for every hostname.

## Network Policies

Every pod outside `kube-system` starts in default deny in both directions, with only cluster DNS allowed. Namespace and workload policies explicitly allow the gateway, same-namespace traffic and required cross-namespace paths. See the [Network Policies infrastructure page](../infrastructure/network-policies.md) for the full policy breakdown per namespace.

!!! warning "Policy coverage and management-network boundaries"
    Policies allow DNS, API and application paths explicitly. Some exceptions allow `world` on HTTPS or broad cluster access, and `kube-system` has no policies. This does not substitute for firewall isolation of Proxmox and NAS management. Verify positive and negative connection tests before tightening those boundaries.

## VPN Sidecar Architecture

qBittorrent runs beside a Gluetun VPN sidecar in the `downloads` pod. The containers share one network namespace, so all of qBittorrent's egress goes through the VPN tunnel.

```mermaid
flowchart TD
    subgraph vpnPod["Pod: downloads"]
        gluetun["Gluetun Container\n(PIA VPN)"]
        qbit["qBittorrent Container"]
        gluetun ---|"shared network\nnamespace"| qbit
    end

    subgraph network["Network Flow"]
        internet["Internet"]
        vpnTunnel["VPN Tunnel\n(PIA)"]
        localNet["Local Network\n192.168.10.0/24"]
    end

    gluetun -->|"all egress via\nVPN tunnel"| vpnTunnel
    vpnTunnel --> internet
    localNet -->|"port 8080 (qBit)"| gluetun
    internet -->|"dynamic port\n(PIA port forwarding)"| gluetun
```

Gluetun creates the tunnel interface and its firewall rules, which is why it needs `NET_ADMIN`. [Downloads](../apps/downloads.md) holds its configuration.

!!! warning "Kill Switch"
    If the VPN tunnel drops, Gluetun's firewall keeps any traffic from leaving the pod outside the tunnel, so download traffic never leaves through the home connection.
