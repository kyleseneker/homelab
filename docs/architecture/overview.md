# Architecture Overview

A high-level view of the homelab: the provisioning pipeline, how the cluster's components are grouped, and naming conventions.

## Provisioning Pipeline

Five stages take the hardware to a Kubernetes cluster running the homelab workloads.

```mermaid
flowchart LR
    subgraph stage1["Stage 1: Hypervisor"]
        ansible1["Ansible"] --> proxmox["Proxmox VE"]
    end

    subgraph stage2["Stage 2: VM Template"]
        packer["Packer"] --> template["K8s Node Template"]
    end

    subgraph stage3["Stage 3: Virtual Machines"]
        terraform["Terraform"] --> vms["VM Instances"]
    end

    subgraph stage4["Stage 4: Kubernetes"]
        ansible2["Ansible"] --> kubeadm["kubeadm Cluster"]
    end

    subgraph stage5["Stage 5: Workloads"]
        argocd["Argo CD"] --> apps["Applications"]
    end

    stage1 --> stage2
    stage2 --> stage3
    stage3 --> stage4
    stage4 --> stage5
```

**Stage 1: Hypervisor Provisioning.** Ansible configures the Proxmox VE host: network bridges and VLANs, the host firewall, repositories and patching, IOMMU and PCI mappings, UPS shutdown, host metrics, the HCP Terraform agent and the Proxmox API token.

**Stage 2: VM Template.** Packer builds a K8s-ready Ubuntu 24.04 VM template on Proxmox using the `proxmox-iso` builder with Ubuntu autoinstall. The template is provisioned with Ansible roles (`base`, `k8s_prereqs`, the node patching roles, and the install tasks of `nfs` and `igpu`), so every node cloned from it already has the container runtime, kubeadm, NFS client and iGPU drivers.

**Stage 3: VM Provisioning.** Terraform clones the Packer-built template to provision VMs, assigning per-node compute resources, IP addresses, and PCI device passthrough via cloud-init.

**Stage 4: Kubernetes Bootstrap.** Ansible bootstraps the kubeadm cluster: NFS mounts, iGPU device verification, control-plane initialization with Secret encryption through the AWS KMS plugin ([ADR-036](../decisions/036-etcd-secret-encryption.md)), worker joins, Cilium, node patching and disk limits, and the workers' IoT VLAN NICs. Roles already baked into the template are skipped.

**Stage 5: Workload Deployment.** `make k8s-bootstrap` installs Argo CD, which then manages its own installation ([ADR-035](../decisions/035-argocd-self-management.md)) and every cluster workload. An ApplicationSet with a Git File Generator discovers per-app `config.yml` files and generates an independent Application for each component. See [GitOps](gitops.md).

## Components

The cluster's Applications fall into two groups:

- **Infrastructure** (`k8s/clusters/homelabk8s01/infrastructure/`): secrets (Vault, External Secrets), certificates and the Cilium Gateway, storage provisioners and Garage, policy, monitoring and logging, backups and restore tests, SSO, and capacity tooling. [Infrastructure Components](../infrastructure/index.md) lists each one with its namespace and chart version, and the dependency layers the cluster converges through.
- **Apps** (`k8s/clusters/homelabk8s01/apps/`): the media stack, [Arrchitect](../apps/arrchitect.md) (which configures the media apps), Home Assistant, Homepage and Uptime Kuma. See [Applications](../apps/index.md).

## Naming Conventions

| Pattern | Example | Description |
|---|---|---|
| `homelabpve##` | `homelabpve01` | Proxmox VE hypervisor nodes |
| `homelabk8s##` | `homelabk8s01` | Kubernetes cluster identifiers |
| `cluster-node-#` | `homelabk8s01-node-1` | Individual Kubernetes nodes within a cluster |

## Repository Structure

The repository is organized by tool, then by cluster. See [Repository Layout](../reference/repo-layout.md) for the annotated tree.

!!! info "Single Source of Truth"
    The Git repository is the source of truth for cluster state. Argo CD's automated sync, with pruning and self-healing, reverts changes made directly to the cluster.
