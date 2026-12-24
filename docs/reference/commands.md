# Commands

All operational commands are defined as Makefile targets. Proxmox targets (`pve-*`) accept `PVE_HOST=<name>` (default: `homelabpve01`). Kubernetes targets (`k8s-*`) accept `CLUSTER=<name>` (default: `homelabk8s01`).

## Documentation

| Command | Description |
|---------|-------------|
| `make docs` | Build the docs site, failing on a broken link |
| `make docs-serve` | Serve the docs site locally |

## Setup

| Command | Description |
|---------|-------------|
| `make deps` | Install Ansible Galaxy collections |
| `make vault-create` | Create an empty vault.yml ready to edit and encrypt |
| `make vault-edit` | Edit vault.yml (decrypts in-place, re-encrypts on save) |
| `make vault-encrypt` | Encrypt vault.yml |
| `make vault-decrypt` | Decrypt vault.yml (for manual editing) |

## Packer

| Command | Description |
|---------|-------------|
| `make packer-init` | Initialize Packer plugins |
| `make packer-validate` | Validate Packer template |
| `make packer-build` | Build the K8s node VM template on Proxmox with a temporary build token |

## Proxmox

| Command | Description |
|---------|-------------|
| `make pve-configure` | Configure the Proxmox host (repos, IOMMU, network, UPS, host metrics, API tokens and certificate, HCP Terraform agent) |
| `make pve-firewall` | Apply only the Proxmox datacenter and host firewall ([ADR-016](../decisions/016-vlan-segmentation.md)) |
| `make pve-network` | Apply only host networking; needs console access ([ADR-016](../decisions/016-vlan-segmentation.md)) |
| `make pve-node-exporter` | Install node-exporter and the NVMe collector on the host |
| `make pve-ups` | Configure the UPS driver, NUT server and shutdown monitor |
| `make pve-api-access` | Apply the Terraform and [Proxmox CSI](../infrastructure/proxmox-csi.md#proxmox-access) identities: roles, pool and tokens |
| `make pve-acme` | Order the API certificate with Proxmox's ACME client and track its expiry ([Proxmox CSI](../infrastructure/proxmox-csi.md#certificate)) |
| `make pve-ssh` | SSH into Proxmox host |

## Kubernetes

| Command | Description |
|---------|-------------|
| `make k8s-init` | Initialize Terraform for K8s VMs |
| `make k8s-plan` | Preview K8s VM changes |
| `make k8s-infra` | Provision K8s VMs on Proxmox |
| `make k8s-configure` | Bootstrap K8s cluster via Ansible |
| `make k8s-control-plane` | Apply control-plane settings only: API server flags, audit policy, KMS plugin and Secret encryption |
| `make k8s-deploy` | Ordered deploy: VMs + cluster + kubeconfig + Argo CD |
| `make k8s-destroy` | Tear down all K8s VMs |
| `make k8s-bootstrap` | Install Argo CD and its self-managing Applications on a new cluster, or repair a broken install |
| `make k8s-backup` | Trigger an on-demand Velero backup |
| `make k8s-backup-status` | Show Velero backup and schedule status |
| `make k8s-restore` | List available Velero backups for restore |
| `make k8s-kubeconfig` | Copy kubeconfig from control plane to local machine |
| `make k8s-ssh-cp` | SSH into control plane |
| `make k8s-node-disk` | Cap node journals and set kubelet image cleanup, one node at a time ([node disk limits](../infrastructure/alerting.md#node-health)) |
| `make k8s-node-topology` | Set the kubelet's Proxmox region and zone labels ([ADR-040](../decisions/040-proxmox-csi-volumes.md)) |
| `make k8s-iot-nic` | Configure the workers' IoT VLAN NIC for Multus attachments ([ADR-028](../decisions/028-multus-iot-attachments.md)) |
| `make cilium-upgrade` | Upgrade Cilium with Gateway API and L2 announcements on an existing cluster |

## Recovery Drills

Drills build disposable machines behind the drill fence ([ADR-037](../decisions/037-disposable-recovery-drills.md)). See [Recovery Drills](../runbooks/recovery-drills.md) and [Drill Fence](../infrastructure/drill-fence.md).

| Command | Description |
|---------|-------------|
| `make drill-fence` | Fence the drill bridge with the forward proxy, registry caches and time (apply `pve-firewall` first) |
| `make drill-fence-check` | Prove the fence from a scratch address on its bridge |
| `make drill-access` | Create the drill provisioning identity on Proxmox and check the template |
| `make drill-permissions` | Restore the drill identity's VM permissions; Proxmox drops them with each deleted VM |
| `make drill-init` | Initialize the drill Terraform workspace (`terraform/hosts/drills`) |
| `make drill-up` | Restore the drill identity's permissions and create a drill's machines (`DRILL=control-plane` or `rebuild`) |
| `make drill-node` | Fit a drill's machines to the fence and start the site machine's stand-ins (`DRILL`; `TAGS=drill_kms_proxy` after restoring the KMS plugin) |
| `make drill-cluster` | Build the rebuild drill's cluster with production's cluster playbook |
| `make drill-tunnel` | Forward the drill's API server to `localhost:16443` and its stand-in bucket to `:13900` until stopped |
| `make drill-kubeconfig` | Copy the drill cluster's kubeconfig to `.lab/kubeconfig`, reached through `drill-tunnel` |
| `make drill-gpu` | Stand in for production's iGPU on the drill's node-3 |
| `make drill-bootstrap` | Install Argo CD and production's ApplicationSet with the drill overlay |
| `make drill-copy` | Copy the Velero offsite backups with the read-only drill user onto the stand-in bucket |
| `make drill-ssh` | SSH to a drill machine through Proxmox (`DRILL_HOST=172.26.0.20`, optional `CMD`) |
| `make drill-down` | Destroy every drill machine and the drill's local copies |

## Validation

| Command | Description |
|---------|-------------|
| `make k8s-render` | Render Helm/Kustomize resources and validate their schemas without contacting the cluster |
| `make k8s-crd-schemas` | Generate schemas from the pinned Arrchitect chart, vendored Gateway CRDs and Cilium CRDs at the pinned Cilium version |
| `make k8s-check-alerts` | Audit current series referenced by local alert and recording rules |

Run `make k8s-render` before pushing any change under `k8s/`. It is the only check that exercises `config.yml` and `values.yml`, which kubeconform skips.

## HashiCorp Vault

| Command | Description |
|---------|-------------|
| `make vault-init` | Initialize Vault and configure ESO integration (one-time) |
| `make vault-put-secret` | Patch one Vault field safely (`SECRET_PATH=... KEY=...`; prompts for the value) |
| `make vault-status` | Show Vault seal status |
| `make media-keys-adopt` | Copy each *arr app's live API key into Vault at `homelab/apps/media` (never prints the key) |

## AWS

`terraform/aws` holds the KMS keys for Vault auto-unseal and etcd Secret encryption, the offsite backup bucket, the household domain's Route 53 zone, and the IAM users for those keys, offsite backups, the restore test and the ACME DNS-01 challenges of cert-manager and the Proxmox host.

| Command | Description |
|---------|-------------|
| `make aws-init` | Initialize Terraform for AWS resources |
| `make aws-plan` | Preview AWS resource changes |
| `make aws-apply` | Apply the AWS resources |

## Examples

Override the default host or cluster by passing variables to `make`:

```bash
make PVE_HOST=homelabpve02 pve-configure
make CLUSTER=homelabk8s02 k8s-deploy
```

## Credentials and Context

Make defaults `KUBECONFIG` to the repository's kubeconfig. Set it explicitly when using another cluster; `CLUSTER` selects Terraform and inventory paths but does not verify the API server identity. `make k8s-deploy` fetches its kubeconfig before applying bootstrap resources.

Vault helper commands own and clean up their port-forward. If port 8200 is occupied they fail without stopping the other process; set `VAULT_PORT` to an available local port. Export the token without placing it in shell history. The helper prompts for the secret value without echoing it; scripts can export `VAL` instead:

```bash
make vault-put-secret SECRET_PATH=apps/vpn KEY=OPENVPN_PASSWORD
```

The helper patches existing KV v2 data. Its create fallback uses CAS 0 and cannot overwrite an existing secret after a failed patch. A concurrent change or insufficient permissions fails explicitly.

The alert audit uses Prometheus's experimental `parse_query` endpoint and fails explicitly on unsupported responses. It skips selectors used only inside absence functions, while checking the same selector used outside them. It checks current presence, not historical coverage, thresholds, joins, deployed-rule drift or notification delivery. Exit 1 means missing series; exit 2 means a parsing/API/query error.
