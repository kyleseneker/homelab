# Homelab

Infrastructure-as-code for a self-hosted Kubernetes homelab. Ansible configures Proxmox hosts, Packer builds VM templates, Terraform provisions VMs, Ansible bootstraps Kubernetes clusters, and Argo CD manages workloads via GitOps.

## At a Glance

| Host | Hardware | Role | Clusters |
|------|----------|------|----------|
| homelabpve01 | [Minisforum MS-01](reference/hardware.md#minisforum-ms-01-homelabpve01) (i9-13900H, 64GB DDR5, 2TB NVMe) | Proxmox VE | homelabk8s01 |

| Cluster | Nodes | Purpose |
|---------|-------|---------|
| homelabk8s01 | [1 control plane + 2 workers](reference/hardware.md#vm-allocation) | Media stack, Home Assistant |

| Network | Details |
|---------|---------|
| Router | [UniFi Dream Router 7](architecture/network-infrastructure.md) |
| Switch | USW-16-PoE (16x GbE PoE + 2x 1G SFP) |
| Storage | [UNAS Pro](reference/hardware.md#unas-pro) (1x 8TB WD Red Plus, NFS) |
| VLANs | [Default (192.168.1.0/24), Homelab (192.168.10.0/24), IoT (192.168.20.0/24), Management (192.168.99.0/24)](architecture/network-infrastructure.md#vlans) |

## How It All Fits Together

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

## Documentation

| Section | What You'll Find |
|---------|-----------------|
| [Getting Started](getting-started/quick-start.md) | Prerequisites, deployment walkthrough, configuration reference |
| [Architecture](architecture/overview.md) | System design, GitOps flow, networking, storage, monitoring |
| [Apps](apps/index.md) | Per-app details for the media stack, Arrchitect, Home Assistant, Homepage and Uptime Kuma |
| [Infrastructure](infrastructure/index.md) | Every infrastructure component: charts, config, and integration |
| [Runbooks](runbooks/disaster-recovery.md) | Operational procedures: DR, upgrades, troubleshooting |
| [Decisions](decisions/001-kubeadm-cluster-bootstrap.md) | Architecture decision records |
| [Roadmap](roadmap/index.md) | Assessment of known gaps and the phased plan to close them |
| [Reference](reference/commands.md) | Makefile commands, service URLs, repo layout, hardware inventory |
