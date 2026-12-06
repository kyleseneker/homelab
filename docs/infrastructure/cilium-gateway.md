# Cilium Gateway API

Cilium is both the CNI and the Gateway API controller. It routes HTTPS by hostname to backend services through HTTPRoute resources.

## Details

| Field | Value |
|-------|-------|
| Cilium | 1.20.4, installed by Ansible (`k8s_control_plane_cilium_version` in `ansible/playbooks/group_vars/all/vars.yml`) |
| Gateway API CRDs | v1.6.3, standard channel |
| Gateway Class | `cilium` |
| Gateway Name | `homelab-gateway` |
| Namespace | `default` |
| Listeners | HTTPS (443), HTTP (80, redirect only), each for `*.home.seneker.io` and `home.seneker.io` |
| TLS | `home-gateway-tls` for `*.home.seneker.io` and `home.seneker.io`, from Let's Encrypt via cert-manager |
| IP Pool | `192.168.10.200-250` (CiliumLoadBalancerIPPool) |

## Key Configuration

### Gateway

The `homelab-gateway` resource defines four listeners. A wildcard listener does not match the bare `home.seneker.io`, which serves Homepage, so it has its own pair:

- **`https-home` (443):** Terminates TLS for `*.home.seneker.io` with `home-gateway-tls`. Allows routes from all namespaces.
- **`https-home-root` (443):** Terminates TLS for `home.seneker.io` with the same certificate. Allows routes from all namespaces.
- **`http-home` and `http-home-root` (80):** Accept traffic for the same names and redirect it to HTTPS (`gateway/http-redirect.yml`).

The Gateway requests 192.168.10.201 through `spec.addresses`, because the UniFi wildcard record `*.home.seneker.io` and the bare `home.seneker.io` record point at it ([DNS](../architecture/network-infrastructure.md#dns)). Cilium copies the address to the generated `cilium-gateway-homelab-gateway` Service as the `io.cilium/lb-ipam-ips` annotation, so LB-IPAM keeps the same IP when the Gateway or Service is recreated. If the requested address cannot be assigned, Cilium reports `Programmed=False` with reason `AddressNotUsable`.

### TLS Secret Sync

The Cilium operator copies `home-gateway-tls` into the `cilium-secrets` namespace, and each agent serves it to its node's Envoy over SDS. The operator checks for the Gateway API CRDs once at startup. If that check fails, for example because the API server is still warming up after node-1 reboots, the operator runs without its Gateway API controller until it restarts ([cilium#48083](https://github.com/cilium/cilium/issues/48083)). It then stops reconciling Gateway resources and deletes the synced secret. Agents that already loaded the certificate keep serving it, but an agent that restarts afterwards gives its Envoy none, and HTTPS through the gateway on that node is reset.

`CiliumGatewaySecretMissing` fires when `cilium-secrets` is empty, which also stops kured from rebooting further nodes. Restart the operator with `kubectl -n kube-system rollout restart deployment/cilium-operator`. Confirm the secret is back in `cilium-secrets` and that `cilium-dbg envoy admin certs` in each agent lists `*.home.seneker.io`.

### L2 Announcements

Cilium's L2 announcement policy advertises LoadBalancer IPs over ARP on the local network:

- **CiliumLoadBalancerIPPool (`homelab-pool`):** Allocates IPs from `192.168.10.200-250`.
- **CiliumL2AnnouncementPolicy (`homelab-l2`):** Announces every LoadBalancer IP, on `eth0` only, so a worker's VLAN 20 NIC never answers ARP for them ([ADR-028](../decisions/028-multus-iot-attachments.md)).

### Gateway API CRDs

The `gateway-api` Argo CD Application installs the Gateway API CRDs from upstream manifests in `k8s/components/gateway-api/`. They must exist before the Gateway. If the Gateway syncs first, it fails and Argo CD retries until the CRDs land.

The directory vendors the unmodified standard-channel files for the resources Cilium 1.20 requires: GatewayClass, Gateway, HTTPRoute, GRPCRoute, ReferenceGrant, TLSRoute and BackendTLSPolicy. Do not run a Cilium 1.19 operator against this set, because it treats the TLSRoute CRD's unserved `v1alpha2` as installed. The [Cilium upgrade procedure](../runbooks/upgrading-kubernetes.md#upgrade-cilium) covers rollback. The directory leaves out `safe-upgrades.gateway.networking.k8s.io`, the ValidatingAdmissionPolicy upstream bundles from v1.5. That policy blocks CRD downgrades below v1.5, and the bootstrap's `kubectl wait --for=condition=Established` over this directory cannot wait on a non-CRD object. Upgrade the CRDs one minor at a time and keep every version the running Cilium release requires.

## Cluster Integration

Applications define HTTPRoute resources that bind to `homelab-gateway`. In an app-template chart:

```yaml
route:
  main:
    enabled: true
    kind: HTTPRoute
    parentRefs:
      - group: gateway.networking.k8s.io
        kind: Gateway
        name: homelab-gateway
        namespace: default
        sectionName: https-home
    hostnames:
      - <app>.home.seneker.io
    rules:
      - matches:
          - path:
              type: PathPrefix
              value: /
        backendRefs:
          - name: <service-name>
            port: <port>
```

The CRDs come from the `gateway-api` Application. The Gateway, its certificate, the HTTP redirect and the L2 pool and policy come from the separate `gateway` Application.

## Upstream Documentation

- Gateway API: <https://gateway-api.sigs.k8s.io>
- Cilium Gateway API: <https://docs.cilium.io/en/stable/network/servicemesh/gateway-api/>
