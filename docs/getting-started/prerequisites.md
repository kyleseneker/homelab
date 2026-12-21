# Prerequisites

Before deploying the homelab, ensure the following hardware, software, and credentials are in place.

## Hardware

### Proxmox Host

A machine running **Proxmox VE** with:

- SSH access as `root` (password or key-based)
- Sufficient CPU, memory, and storage for the Kubernetes VMs you plan to provision

### NAS

A **UniFi NAS** (or another NFS server) with an NFS export allowed from the Kubernetes node subnet. [Configuration](configuration.md#kubernetes-manifests) lists the files that record its export path.

## Credentials

### PIA VPN

A **Private Internet Access** (PIA) VPN subscription. Its username and password go into the VPN secret used by the Gluetun sidecar in the qBittorrent pod.

### AWS

An **AWS account**. Nothing here is optional:

- **Vault auto-unseal** uses a KMS key. Without it, Vault stays sealed after every pod restart and every secret in the cluster is unavailable.
- **etcd Secret encryption** uses a second KMS key. The control plane encrypts Secrets with it from its first start ([ADR-036](../decisions/036-etcd-secret-encryption.md)).
- **Offsite backups** use an S3 bucket for the daily Velero offsite backup and the daily etcd and Vault snapshots.

`terraform/aws` provisions the KMS keys, the bucket and the IAM users. Run it before the first `make k8s-configure`; see [Configuration &rarr; AWS](configuration.md#aws).

## Local Machine

Install the following tools on the machine you will run deployments from:

| Tool | Purpose |
|------|---------|
| [Packer](https://developer.hashicorp.com/packer/install) | Build K8s node VM templates on Proxmox |
| [Terraform](https://developer.hashicorp.com/terraform/install) | Provision VMs on Proxmox |
| [Ansible](https://docs.ansible.com/ansible/latest/installation_guide/) | Configure Proxmox hosts and bootstrap Kubernetes |
| [kubectl](https://kubernetes.io/docs/tasks/tools/) | Interact with the Kubernetes cluster |
| [Vault CLI](https://developer.hashicorp.com/vault/install) | Manage secrets in HashiCorp Vault |
| [Velero CLI](https://velero.io/docs/main/basic-install/) | Manage cluster backups |
| [Helm](https://helm.sh/docs/intro/install/), [kustomize](https://kubectl.docs.kubernetes.io/installation/kustomize/) and [kubeconform](https://github.com/yannh/kubeconform) | Required by `make k8s-render` |
| [Cilium CLI](https://docs.cilium.io/en/stable/gettingstarted/k8s-install-default/#install-the-cilium-cli) | Required by `make cilium-upgrade` |
| Python 3 with PyYAML | Repository scripts and unit tests |
| `xorriso`, `mkisofs` or macOS `hdiutil` | Packer builds the installer seed ISO with one of them |
| [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) | Retrieve offsite backups during disaster recovery |
| SSH key pair | Used by Terraform and Ansible to access VMs |

!!! tip
    Run `make deps` to install the required Ansible Galaxy collections. All other tools listed above must be installed manually.

## Bootstrap dependencies

Before `make pve-configure`, set the host inventory and store an HCP Terraform agent token, a private UPS monitor password, an ACME contact address and the Proxmox certificate's Route 53 key in Ansible Vault. The playbook changes host networking and can reboot for IOMMU, so run it in a maintenance window with console access. HCP Terraform needs its two workspaces and an agent pool that reaches the private Proxmox endpoint. The [Quick Start](quick-start.md) walks through each step.
