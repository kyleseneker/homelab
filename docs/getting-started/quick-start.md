# Quick Start

A walkthrough from a configured Proxmox host to the Kubernetes platform managed by Argo CD. Platform versions are pinned in `ansible/group_vars/all/vars.yml`. Check the Kubernetes pin against [Upgrading Kubernetes](../runbooks/upgrading-kubernetes.md) before building a new cluster on it.

## 1. Install Dependencies

```bash
make deps
```

This installs the required Ansible Galaxy collections. Install the other tools by hand; see [Prerequisites](prerequisites.md).

## 2. Configure Proxmox Host Inventory

Edit the Proxmox inventory file with the IP address of your Proxmox host:

```
ansible/inventory/homelabpve01/hosts.yml
```

## 3. Configure the Proxmox Host

```bash
make pve-configure
```

This playbook configures networking, the host firewall, repositories and patching, IOMMU, UPS shutdown, host metrics, the HCP Terraform agent, the Proxmox API tokens and the API's certificate. It can reboot the host when IOMMU settings change. Configuring the host never upgrades its packages; [Configuration](configuration.md#proxmox-bootstrap-secrets-and-template-ownership) describes the patch window. Store `vault_tfc_agent_token`, `vault_pve_ups_upsmon_password`, `vault_pve_acme_contact` and the `proxmox-acme-dns01` key from `terraform/aws` (`vault_proxmox_acme_aws_access_key_id`, `vault_proxmox_acme_aws_secret_access_key`) in Ansible Vault before running it.

!!! warning
    The role stores a new API token in `/root/.terraform-api-token` on the Proxmox host; it does not print the secret. Put the token in the HCP Terraform workspace as a sensitive variable. Template builds use their own temporary token.

## 4. Build the K8s Node VM Template

Configure Packer variables:

```bash
cp packer/k8s-node/k8s-node.auto.pkrvars.hcl.example packer/k8s-node/k8s-node.auto.pkrvars.hcl
```

Edit `packer/k8s-node/k8s-node.auto.pkrvars.hcl` with your Proxmox URL, node name, ISO and storage pools. `make packer-build` supplies the API token and build SSH key. See the [Configuration](configuration.md#packer) page for details.

Build the template:

```bash
make packer-init
make packer-build
```

This creates template `9000` with Ubuntu 24.04, containerd, kubeadm, the NFS client and iGPU drivers. Before conversion, Packer locks the build password, requires SSH keys, removes installer network configuration, and resets cloud-init, SSH host keys and machine identity. Terraform clones this template in the next step. Before using a newly built template, boot a disposable clone and check its IP, SSH key login, unique host keys and locked password.

!!! note
    The template build takes roughly 10--15 minutes. The Packer build boots the ISO, runs Ubuntu autoinstall, then provisions the VM with Ansible roles before converting it to a template.

## 5. Configure Terraform

Edit `terraform/hosts/homelabk8s01/terraform.tfvars` (`terraform.tfvars.example` shows the minimal shape) and fill in:

- The Proxmox endpoint and node name (store `proxmox_api_token` as a sensitive HCP Terraform workspace variable)
- VM IP addresses
- SSH public key contents
- Node definitions (roles, cores, memory, PCI devices)

See the [Configuration](configuration.md#terraform) page for a full reference.

## 6. Configure Ansible

Edit the following files:

| File | What to configure |
|------|-------------------|
| `ansible/inventory/homelabk8s01/hosts.yml` | K8s node IPs (must match the IPs in `terraform.tfvars`) |
| `ansible/inventory/homelabk8s01/group_vars/all.yml` | `nas_ip`, `nfs_nas_export_path`, `nfs_mount_path` |
| `ansible/group_vars/all/vars.yml` | `base_timezone`, `base_media_uid`, `base_media_gid` |

See the [Configuration](configuration.md#ansible) page for details.

Initialize both HCP Terraform workspaces with `terraform login`, `make k8s-init`, and `make aws-init`. The `homelab-homelabk8s01` workspace must use the configured agent pool to reach the private Proxmox endpoint; set workspace variables there when using remote execution.

## 7. Configure Kubernetes Manifests

Several K8s manifest files contain values specific to your environment (IP addresses, Git repo URL, timezone). See the [Configuration](configuration.md#kubernetes-manifests) page for the full list of files to edit.

Provision the AWS KMS keys and offsite S3 bucket with `make aws-plan`, then `make aws-apply`. Before deploying, put the etcd encryption access key in Ansible Vault as `vault_k8s_kms_access_key_id` and `vault_k8s_kms_secret_access_key` ([Configuration &rarr; AWS](configuration.md#aws)). Follow the [Vault bootstrap instructions](../infrastructure/vault.md) to supply `vault-aws-kms` in the `vault` namespace before expecting Vault to become Ready. KMS bootstrap credentials cannot come from an ExternalSecret backed by the Vault they must unseal.

## 8. Deploy Everything

```bash
make k8s-deploy
```

This command:

1. Provisions VMs with Terraform
2. Bootstraps Kubernetes with kubeadm, the vendored Gateway API CRDs and Cilium through Ansible
3. Retrieves the cluster kubeconfig into `./kubeconfig`
4. Installs Argo CD and the Applications that manage it and the ApplicationSet

## 9. Get Kubeconfig and Initialize Vault

Point kubectl at the kubeconfig `make k8s-deploy` retrieved (`make k8s-kubeconfig` fetches it again):

```bash
export KUBECONFIG=$(pwd)/kubeconfig
```

Wait for Argo CD to deploy Vault and ESO, then initialize Vault:

```bash
# Wait for Vault pod to be running
kubectl -n vault wait --for=condition=ready pod/vault-0 --timeout=300s

# Initialize Vault (one-time setup: enable KV v2, configure K8s auth)
make vault-init
```

!!! warning "Save the Root Token"
    The init script writes the root token and recovery key to the private `vault-init-keys.json` file (mode 0600). Save them in separate safe locations, then remove that local file. Vault uses AWS KMS auto-unseal; recovery keys cannot replace a lost KMS key. After configuring normal administrative authentication, retire routine use of the root token.

## 10. Populate Secrets in Vault

Write each secret to Vault. Each `*-external-secret.yml` manifest documents the Vault path and required keys:

```bash
# Prompts for the value; do not put credentials in shell history or VAL=.
make vault-put-secret SECRET_PATH=apps/vpn KEY=OPENVPN_USER
make vault-put-secret SECRET_PATH=apps/vpn KEY=OPENVPN_PASSWORD
# Garage: rpcSecret and secretAccessKey are 32-byte hex, accessKeyId is GK plus 24 hex characters.
make vault-put-secret SECRET_PATH=infrastructure/garage KEY=rpcSecret
make vault-put-secret SECRET_PATH=infrastructure/garage KEY=adminToken
make vault-put-secret SECRET_PATH=infrastructure/garage KEY=accessKeyId
make vault-put-secret SECRET_PATH=infrastructure/garage KEY=secretAccessKey

# Repeat for all secrets using the paths and keys in the manifests.
```

ESO syncs secrets from Vault to Kubernetes automatically. Verify the sync status:

```bash
kubectl get externalsecret --all-namespaces
```

All ExternalSecrets should show `SecretSynced` status.

## 11. Access Argo CD

Open [https://argocd.home.seneker.io](https://argocd.home.seneker.io) in your browser.

Retrieve the initial admin password:

```bash
kubectl -n argocd get secret argocd-initial-admin-secret \
  -o jsonpath="{.data.password}" | base64 -d; echo
```

Log in with username `admin` and the password from the command above. From the Argo CD dashboard you can monitor the sync status of all applications as they deploy.

!!! note
    If your browser shows a certificate error, `home-gateway-tls` may not be issued yet. See [Certificate Issues](../runbooks/troubleshooting.md#certificate-issues).
