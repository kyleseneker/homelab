# Infrastructure Components

This section documents the infrastructure layer of the homelab Kubernetes cluster: certificate management, gateway routing, storage, monitoring, backups and the other services applications depend on. It also covers services on the Proxmox host that the cluster relies on, such as [Proxmox host metrics](proxmox-host-metrics.md) and the [drill fence](drill-fence.md).

## Component Overview

| Component | Namespace | Source | Chart / Type | Version |
|-----------|-----------|--------|--------------|---------|
| Vault | vault | helm | vault | 0.35.0 |
| External Secrets | external-secrets | helm | external-secrets | 3.0.0 |
| cert-manager | cert-manager | helm | cert-manager | v1.22.0 |
| Gateway API CRDs | -- | git | (upstream manifests) | v1.6.3 |
| Gateway + Cilium L2 | default | git | (plain manifests) | -- |
| Multus | kube-system | git | (upstream manifest, patched) | v4.3.1 |
| Metrics Server | kube-system | helm | metrics-server | 3.14.0 |
| NFS Provisioner | nfs-provisioner | helm | nfs-subdir-external-provisioner | 4.0.18 |
| Local-Path Provisioner | local-path-storage | git | (plain manifests) | v0.0.39 |
| Proxmox CSI | proxmox-csi | helm | proxmox-csi-plugin | 0.5.17 |
| Garage | garage | helm | app-template | 5.4.0 |
| Velero | backups | helm | velero | 12.2.6 |
| etcd Backup | backups | git | (CronJob) | -- |
| Restore Test | backups | git | (CronJob) | -- |
| Kyverno | kyverno | helm | kyverno | 3.9.2 |
| Kyverno Policies | -- | git | (plain manifests) | -- |
| Network Policies | (multiple) | git | (plain manifests) | -- |
| Intel GPU Operator | intel-gpu-operator | helm | intel-device-plugins-operator | 0.37.3 |
| Intel GPU Plugin | intel-gpu-operator | helm | intel-device-plugins-gpu | 0.37.3 |
| kube-prometheus-stack | monitoring | helm | kube-prometheus-stack | 96.9.0 |
| Loki | monitoring | helm | loki | 22.6.0 |
| Alloy | monitoring | helm | alloy | 1.17.0 |
| Blackbox Exporter | monitoring | helm | prometheus-blackbox-exporter | 12.1.1 |
| NUT Exporter | monitoring | helm | app-template | 5.4.0 |
| SNMP Exporter | monitoring | helm | prometheus-snmp-exporter | 9.22.0 |
| unpoller | monitoring | helm | app-template | 5.4.0 |
| Pushgateway | monitoring | helm | prometheus-pushgateway | 3.11.2 |
| Authentik | auth | helm | authentik | 2026.11.1 |
| Reloader | kube-system | helm | reloader | 2.2.21 |
| Descheduler | kube-system | helm | descheduler | 0.36.0 |
| Kured | kube-system | helm | kured | 6.1.0 |
| VPA | kube-system | helm | vertical-pod-autoscaler | 0.11.0 |
| Goldilocks | goldilocks | helm | goldilocks | 11.3.3 |
| Argo CD Notifications | argocd | git | (ExternalSecret) | -- |

## Deployment Ordering

!!! warning "There is no ordering mechanism"
    The ApplicationSet controller creates the Application objects directly, and no parent Application syncs them. `argocd.argoproj.io/sync-wave` only orders resources within one sync, so a wave annotation on a generated Application does nothing. That includes the one in `local-path-provisioner/config.yml`.

    The cluster converges through `retry: limit 10` with exponential backoff (10s to 3m) plus `selfHeal`. An Application whose dependency is missing fails, backs off and succeeds on a later attempt.

The retry loop resolves this dependency graph:

- **Bootstrap layer**: Vault, External Secrets, cert-manager and the Gateway API CRDs. Almost everything else fails at least once until these exist.
- **Platform layer**: storage provisioners, Garage, Kyverno, metrics and the GPU operator. These need CRDs and certificates from the layer above.
- **Service layer**: the monitoring stack, Velero, Authentik and the GPU device plugin. They consume storage, certificates or load balancer IPs.
- **Consumers**: Alloy ships to Loki, Goldilocks needs the VPA CRDs, and the `argocd-notifications` Application needs External Secrets. These settle last.

This converges reliably but not in a fixed order. A cold bootstrap shows failed Applications for a while before everything goes green. That is expected.
