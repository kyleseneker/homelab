<p align="center">
  <img src="docs/assets/logo.svg" height="160" alt="">
</p>

<h1 align="center">Homelab</h1>

<p align="center">
  Infrastructure-as-code for my homelab.
</p>

<p align="center">
  <a href="https://github.com/kyleseneker/homelab/actions/workflows/validate.yml"><img src="https://github.com/kyleseneker/homelab/actions/workflows/validate.yml/badge.svg" alt="validate"></a>
  <a href="https://github.com/kyleseneker/homelab/actions/workflows/docs.yml"><img src="https://github.com/kyleseneker/homelab/actions/workflows/docs.yml/badge.svg" alt="docs"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/kyleseneker/homelab" alt="license"></a>
</p>

<p align="center">
  <a href="https://kyle.seneker.io/homelab/">Documentation</a> ·
  <a href="docs/getting-started/quick-start.md">Quick Start</a> ·
  <a href="docs/architecture/overview.md">Architecture</a> ·
  <a href="docs/runbooks/disaster-recovery.md">Runbooks</a>
</p>

---

Ansible configures Proxmox hosts, Packer builds VM templates, Terraform provisions VMs, Ansible bootstraps Kubernetes clusters, and Argo CD manages workloads via GitOps.

## At a Glance

| Host | Hardware | Role | Clusters |
|------|----------|------|----------|
| homelabpve01 | Minisforum MS-01 (64GB) | Proxmox VE | homelabk8s01 |

| Cluster | Nodes | Purpose |
|---------|-------|---------|
| homelabk8s01 | 1 control plane + 2 workers | Media stack, Home Assistant |

## Architecture

```mermaid
flowchart LR
    subgraph iac [Infrastructure as Code]
        Ansible1["Ansible"]
        Packer["Packer"]
        Terraform["Terraform"]
        Ansible2["Ansible"]
    end

    subgraph platform [Platform]
        Proxmox["Proxmox VE"]
        Template["VM Template"]
        VMs["Ubuntu VMs"]
        K8s["Kubernetes"]
    end

    subgraph gitops [GitOps]
        Git["Git Repo"]
        ArgoCD["Argo CD"]
    end

    subgraph workloads [Workloads]
        Infra["Infrastructure"]
        Apps["Applications"]
    end

    Ansible1 -->|"configure host"| Proxmox
    Packer -->|"build template"| Template
    Proxmox --- Template
    Terraform -->|"clone & provision"| VMs
    Template --- VMs
    Ansible2 -->|"bootstrap cluster"| K8s
    VMs --- K8s
    Git -->|"source of truth"| ArgoCD
    ArgoCD -->|"sync"| Infra
    ArgoCD -->|"sync"| Apps
    K8s --- ArgoCD
```

| Category | Components |
|----------|------------|
| VM Templates | Packer (proxmox-iso, Ubuntu autoinstall) |
| Cluster | kubeadm, Cilium CNI, Multus (IoT VLAN attachments), etcd Secret encryption through AWS KMS |
| GitOps | Self-managed Argo CD with an ApplicationSet, Renovate |
| Networking | Cilium Gateway API, Cilium L2, cert-manager (Let's Encrypt) |
| Storage | NFS dynamic provisioning, Proxmox CSI disks (SQLite workloads), Garage (S3-compatible object storage) |
| Secrets | HashiCorp Vault (AWS KMS auto-unseal) + External Secrets Operator |
| Auth | Authentik SSO (proxy outpost, OIDC for Grafana and Argo CD, LDAP for Jellyfin) |
| Monitoring | Prometheus, Thanos Querier, Grafana, Loki, Alloy, Alertmanager, Exportarr, NUT Exporter, SNMP Exporter, unpoller, Blackbox Exporter, Pushgateway, Uptime Kuma |
| Backups | Velero (Garage on-site + AWS S3 offsite), etcd snapshots, Vault snapshots, application database dumps, nightly restore tests |
| Capacity | VPA + Goldilocks (recommend-only) |
| Policy | Kyverno admission policies |
| Automation | Reloader, Descheduler, kured, Renovate, Arrchitect |
| Network Security | CiliumNetworkPolicies (namespace isolation) |
| Hardware | Intel iGPU passthrough |

## Quick Start

```bash
make deps              # install Ansible Galaxy collections
make pve-configure     # configure Proxmox host
make packer-init       # install Packer plugins
make packer-build      # build K8s node VM template
make k8s-deploy        # provision VMs, bootstrap K8s, fetch kubeconfig, install Argo CD
```

See the [full quick start guide](docs/getting-started/quick-start.md) for configuration steps and Vault setup.

## Documentation

| Document | Description |
|----------|-------------|
| [Getting Started](docs/getting-started/quick-start.md) | Prerequisites, deployment walkthrough, configuration reference |
| [Architecture](docs/architecture/overview.md) | System design, GitOps flow, networking, storage, monitoring |
| [Apps](docs/apps/index.md) | Per-app details for the media stack, Arrchitect, Home Assistant, Homepage and Uptime Kuma |
| [Infrastructure](docs/infrastructure/index.md) | Every infrastructure component: charts, config, and integration |
| [Runbooks](docs/runbooks/disaster-recovery.md) | Operational procedures: DR, upgrades, troubleshooting |
| [Decisions](docs/decisions/001-kubeadm-cluster-bootstrap.md) | Architecture decision records |
| [Roadmap](docs/roadmap/index.md) | Assessment of known gaps and the phased plan to close them |
| [Reference](docs/reference/commands.md) | Makefile commands, service URLs, repo layout, hardware inventory |

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
