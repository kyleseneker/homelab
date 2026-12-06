# Adding Infrastructure

This runbook covers three procedures for expanding the homelab: adding a Proxmox host, adding a worker node to the cluster, and creating a new Kubernetes cluster.

## Adding a New Proxmox Host

Use this procedure when introducing a new physical machine running Proxmox VE.

1. Create the Ansible inventory directory for the new host:

    ```bash
    mkdir -p ansible/inventory/<pve-host>/group_vars/all
    ```

2. Create `ansible/inventory/<pve-host>/hosts.yml` with the host IP:

    ```yaml
    all:
      hosts:
        <pve-host>:
          ansible_host: <ip-address>
          ansible_user: root
    ```

    Host settings go in `group_vars/all/vars.yml`, following `ansible/inventory/homelabpve01`. The `pve_network` role defaults hold `homelabpve01`'s addresses, so override them. The firewall and VLAN filtering start off. Turn them on as [Hypervisor Network Isolation](hypervisor-network-isolation.md#turn-the-controls-on) describes.

3. Run the Proxmox configuration playbook:

    ```bash
    make PVE_HOST=<pve-host> pve-configure
    ```

    This applies every role in `ansible/playbooks/pve-host.yml`, including networking, the firewall, patching, IOMMU, PCI mappings, the dedicated Terraform API identity and the HCP Terraform agent.

4. The API token is not printed in Ansible output. The role saves it in `/root/.terraform-api-token` on the Proxmox host with mode `0600`. Retrieve it through the administrator SSH session and store it as the sensitive `proxmox_api_token` variable of the HCP Terraform workspace.

5. Build the node template on the new host:

    ```bash
    PVE_HOST=<pve-host> make packer-build
    ```

## Adding a New Worker Node

Use this procedure to add a worker node to the cluster.

### 1. Update Terraform Configuration

Add an entry to the `nodes` map in `terraform/hosts/<cluster>/terraform.tfvars`:

```hcl
nodes = {
  # ... existing nodes ...
  <cluster>-node-<n> = {
    role      = "worker"
    ip        = "<ip-address>/24"
    vm_id     = <unique-vm-id>
    cores     = 4
    memory    = 16384
    disk_size = 64
  }
}
```

For a GPU node, also add `tags = ["gpu"]` and `pci_mappings = ["igpu"]`. Every worker gets the IoT VLAN NIC from `iot_nic`, and every node's VXLAN filter gains the new address.

### 2. Update Ansible Inventory

Add the node to `ansible/inventory/<cluster>/hosts.yml` under the `workers` group. If it has the GPU for hardware transcoding, add it to the `gpu` group as well.

### 3. Allow the New Address

Some access lists name the node addresses. A replacement node that reuses a failed node's address needs no changes here.

- Add the address to the NUT and node-exporter rule in `pve_firewall_host_rules` in `ansible/inventory/homelabpve01/group_vars/all/vars.yml`, then run `make pve-firewall`.
- Add it to the NAS's NFS export of the media share, which allows only the node addresses. Without it, the `nfs` role cannot mount the share.

### 4. Provision and Join

```bash
make k8s-infra
cd ansible
ansible-playbook --vault-password-file ../.vault-password \
  -i inventory/<cluster>/hosts.yml playbooks/k8s-cluster.yml \
  --limit <cluster>-node-<n>
```

Terraform creates the VM and updates the other nodes' VXLAN filters. The worker role mints a 15-minute join token on the control plane, joins the node and revokes the token.

### 5. Verify

- `kubectl get nodes` shows the node Ready within a few minutes.
- `cilium-health status` on every agent reports the new node reachable.
- `findmnt /media` on the node shows the NAS share.

## Adding a New Cluster

Use this procedure to stand up a second Kubernetes cluster beside the existing one. The repository is single-cluster today, so expect to adapt the bootstrap.

### 1. Create Terraform Configuration

```bash
mkdir -p terraform/hosts/<cluster>
# Export tracked files only: do not copy state, .terraform, or local credentials.
git archive HEAD terraform/hosts/homelabk8s01 | \
  tar -x -C terraform/hosts/<cluster> --strip-components=3
cp terraform/hosts/<cluster>/terraform.tfvars.example \
  terraform/hosts/<cluster>/terraform.tfvars
```

Give the cluster its own HCP Terraform workspace by changing the workspace name in the `cloud` block of `versions.tf`. Copied configuration must never reuse the existing cluster's state. Set the new workspace's `proxmox_api_token` variable, then edit `terraform.tfvars`:

- Name the nodes for the new cluster
- Set VM IDs and addresses that do not overlap with existing clusters
- Adjust node count, resources and PCI passthrough
- Set `l2_pool_cidrs`, `nic_vlan_id` and `iot_nic` for the cluster's network

### 2. Create Ansible Inventory

Create `ansible/inventory/<cluster>/hosts.yml` with the new node addresses. It mirrors `ansible/inventory/homelabk8s01`, with `control_plane`, `workers` and optional `gpu` groups under a `k8s_cluster` parent, and NAS and IoT NIC settings in `group_vars/all.yml`. Shared versions come from `ansible/group_vars/all/vars.yml`.

### 3. Create Kubernetes Manifests

Create the cluster's directories under `k8s/clusters/`:

```bash
mkdir -p k8s/clusters/<cluster>/{infrastructure,apps}
```

- `infrastructure/` holds infrastructure components such as the Gateway, cert-manager and Vault.
- `apps/` holds application workloads. Shared media resources, such as the namespace, shared PV and ConfigMap, live in `apps/media/prereqs` with their own Application.
- Components several clusters can share live in `k8s/components/`.

!!! tip
    Copy and adapt manifests from `k8s/clusters/homelabk8s01/` as a starting point. Update IP addresses, hostnames and other cluster-specific values.

### 4. Configure the Argo CD Bootstrap

The `cluster-apps` ApplicationSet matches only `k8s/clusters/homelabk8s01/**/config.yml`. `make k8s-bootstrap` applies `k8s/bootstrap/argocd` and `k8s/bootstrap/applicationsets` as they are, and the `argocd` and `cluster-apps` Applications there keep production's Argo CD managing itself ([ADR-035](../decisions/035-argocd-self-management.md)). Do not change them to stand up a second cluster.

- **For an Argo CD instance in the new cluster**, create a bootstrap directory for it with a generator glob for its own path and its own self-managing Applications pointing at that directory.
- **For a shared Argo CD instance**, register the second cluster and add a second ApplicationSet with that destination and unique Application names. The current template targets the local cluster API.

### 5. Deploy

`make k8s-kubeconfig` writes to `KUBECONFIG`, which defaults to the production `kubeconfig` file, so give the new cluster its own:

```bash
export KUBECONFIG="$(pwd)/<cluster>.kubeconfig"
make CLUSTER=<cluster> k8s-plan
make CLUSTER=<cluster> k8s-infra
make CLUSTER=<cluster> k8s-configure
make CLUSTER=<cluster> k8s-kubeconfig
```

Then apply the new cluster's bootstrap with that kubeconfig. `make k8s-deploy` and `make k8s-bootstrap` apply production's bootstrap directories.

### 6. Post-Deployment

1. Create the `vault-aws-kms` Secret in the `vault` namespace before Vault starts ([Vault](../infrastructure/vault.md)).
2. Initialize Vault for the new cluster with `make vault-init`.
3. Populate Vault with the secrets the cluster's workloads need.
4. Verify all applications sync in Argo CD.
