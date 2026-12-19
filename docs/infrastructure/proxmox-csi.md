# Proxmox CSI

The [Proxmox CSI plugin](https://github.com/sergelogvinov/proxmox-csi-plugin) provisions each volume as a disk in the Proxmox host's LVM-thin pool and attaches it to the node that runs the claim's pod. When the pod moves, the disk is detached and attached to the new node. Its `proxmox-lvm` StorageClass is for claims that need a local filesystem ([ADR-040](../decisions/040-proxmox-csi-volumes.md)).

## Details

| Field | Value |
|-------|-------|
| Chart | `proxmox-csi-plugin` |
| Repository | `oci://ghcr.io/sergelogvinov/charts` |
| Version | 0.5.17 |
| Namespace | `proxmox-csi` (CreateNamespace=true) |

## Key Configuration

- **StorageClass**: `proxmox-lvm`
    - Disks in `local-lvm`, the host's thin pool, so every volume draws on its free space
    - `WaitForFirstConsumer` binding and the `Retain` reclaim policy
    - ext4 mounted with `noatime`, on a disk with SSD emulation and discard
    - Expansion: raise the claim's request, and the plugin grows the disk and its filesystem while the pod runs
- **Node moves**: When a worker drains, a pod with a `proxmox-lvm` claim restarts on the other worker. Its disk detaches from the old node's VM and attaches to the new one in about 20 seconds, then the application starts.
- **Controller**: One replica on the control-plane node, the only node the host firewall admits to the Proxmox API on port 8006. It connects to `https://proxmox.home.seneker.io:8006` and verifies the host's [Let's Encrypt certificate](#certificate) with its image's system roots.
- **Node plugin**: A DaemonSet on the workers. It formats, mounts and resizes the attached disks, so its main container is privileged, adds `SYS_ADMIN` and mounts host paths under a [Kyverno exception](kyverno.md#pod-security-baseline).
- **Topology**: Each node's kubelet sets `topology.kubernetes.io/region=homelab` and `topology.kubernetes.io/zone=homelabpve01` (`k8s_node_topology` role, `make k8s-node-topology`). The region names the plugin's Proxmox cluster entry, and the zone is the Proxmox node that holds the volume.
- **Disk names**: A volume is a `vm-9999-pvc-<id>` disk in `local-lvm`. 9999 is the plugin's placeholder owner for detached disks, not a VM. The VMs' Terraform module ignores disk changes, so an apply leaves attached volumes in place.

## Proxmox Access

`make pve-api-access` applies the `pve_csi_access` role on the host:

- Pool `homelabk8s01` holds the cluster's VMs and the `local-lvm` storage. Terraform adds each VM through the module's `pool_id`.
- Role `KubernetesCSI` holds `VM.Audit`, `VM.Config.Disk`, `Datastore.Allocate`, `Datastore.AllocateSpace` and `Datastore.Audit`.
- User `kubernetes-csi@pve` and its privilege-separated token `csi` each hold the role on `/pool/homelabk8s01` only.

The token reaches the pool's VMs and every volume in `local-lvm`, but no other VM or storage. Its secret is in Vault at `infrastructure/proxmox-csi` (`tokenSecret`), and the `proxmox-csi-config` ExternalSecret writes it into the plugin's configuration.

To replace the token, remove it on the host with `pveum user token remove kubernetes-csi@pve csi`, run `make pve-api-access` and store the new secret:

```bash
VAL="$(ssh root@192.168.10.2 cat /root/.kubernetes-csi-api-token)" \
  make vault-put-secret SECRET_PATH=infrastructure/proxmox-csi KEY=tokenSecret
```

Then refresh the ExternalSecret and restart the controller, which reads its configuration at startup.

## Certificate

The `pve_acme` role (`make pve-acme`) sets up Proxmox's own ACME client to order a certificate for `proxmox.home.seneker.io` through a Route 53 DNS-01 challenge ([ADR-030](../decisions/030-public-domain-and-certificates.md)). `pve-daily-update` renews it once a third of its lifetime remains. The role needs `vault_pve_acme_contact` and the `proxmox-acme-dns01` IAM user's key, `vault_proxmox_acme_aws_access_key_id` and `vault_proxmox_acme_aws_secret_access_key`, in the host's Ansible Vault. The key comes from the `terraform/aws` outputs.

An hourly timer writes the certificate's expiry to node-exporter's textfile directory. `ProxmoxCertificateExpiring` fires when under 14 days remain, so renewal has been failing for over two weeks ([Alerting](alerting.md#proxmox-host-health)). An expired certificate stops volume changes as an API outage would.

## Network

All of the namespace's pods reach the API server. Only the controller reaches the Proxmox host, on 8006. `deny-proxmox-api` denies that port to every other pod, those in `proxmox-csi` included ([Network Policies](network-policies.md#infrastructure-administration)).

## Volume Usage

The node plugin reports each volume's own filesystem to the kubelet, so `kubelet_volume_stats_*` measure the volume rather than the node's disk. kube-prometheus-stack's default storage rules cover every claim:

| Alert | Severity | For | Condition |
|-------|----------|-----|-----------|
| `KubePersistentVolumeFillingUp` | warning | 1h | Under 15% free and predicted to fill within four days |
| `KubePersistentVolumeFillingUp` | critical | 1m | Under 3% free |
| `KubePersistentVolumeInodesFillingUp` | warning, critical | 1h, 1m | The same thresholds for inodes |

Both go to Slack. To grow a volume, raise its claim's request.

The volumes share the host's `local-lvm` thin pool with the node VMs' disks, and a claim's size does not reserve space in it. `ProxmoxThinPoolFillingUp` watches the pool itself ([Alerting](alerting.md#proxmox-host-health)).

## Backups

Velero backs up pod volumes with its file-system backup by default. Its [volume policy](velero.md#volume-backup) skips every `proxmox-lvm` volume. The applications' exports onto `nfs-client` volumes remain their backup ([ADR-013](../decisions/013-backup-strategy.md)).

## Upstream Documentation

<https://github.com/sergelogvinov/proxmox-csi-plugin>
