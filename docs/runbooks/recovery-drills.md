# Recovery Drills

Drills rehearse the [disaster recovery](disaster-recovery.md) procedures on disposable machines behind the [drill fence](../infrastructure/drill-fence.md) ([ADR-037](../decisions/037-disposable-recovery-drills.md)). Each drill machine carries the hostname and address of the production node it stands in for, so restored certificates and manifests work unchanged. The fence keeps everything a drill restores away from production and the internet.

## Machines

| Resource | Value |
|----------|-------|
| Terraform workspace | `kyleseneker/homelab-homelabrestore01`, one machine set per drill in `drills` |
| Template | Production's Packer template |
| VM IDs | 310 to 319 |
| Drill addresses | `172.26.0.0/24` on `vmbr1`, from `172.26.0.20` |
| Administrator | `drill`, key in `.lab/id_ed25519`, through the Proxmox host |
| Ansible inventory | `ansible/inventory/drill`; its host names differ from production's, so the two never merge |

`make drill-up DRILL=<name>` creates a drill's machines and `make drill-down` destroys them. Machines do not start with Proxmox. `make drill-node` fits them to the fence: production's address beside the drill address, containerd pulling through the registry caches, the host's time server and the apt proxy. It refuses any machine whose address and gateway are not the fence's.

## Before a Drill

1. `make drill-fence-check` passes.
2. A drill machine takes memory that production's VMs already hold, so the host runs above 90% during a drill. Silence `HighNodeMemory` for the host for the drill's length.
3. [Export the AWS credentials](disaster-recovery.md#recover-aws-credentials-from-hcp-terraform) to `.lab/recovery-credentials`, as an outage would need.

## Control-Plane Drill

Rehearses [Lost Control-Plane Node](disaster-recovery.md#lost-control-plane-node) on one machine.

1. `make drill-up` and `make drill-node`.
2. Follow the procedure from its step 2, with these differences:
    - Step 3 copies through the host:

        ```bash
        tar -C .lab/etcd-recovery -cf - . | make -s drill-ssh \
          CMD='sudo install -d -m 0700 /var/tmp/etcd-recovery && sudo tar -C /var/tmp/etcd-recovery -xf -'
        ```

        `make drill-ssh` opens a shell for the steps on the node.

    - Between steps 4 and 5, `make drill-node TAGS=drill_kms_proxy` sends the restored KMS plugin through the fence's proxy, the only change a drill makes to production's configuration.
    - The containerd comparison in step 4 shows only the drill's `config_path`.
3. The drill passes when `kms-providers` reports `ok`, the Secret count matches production's apart from changes since the snapshot, and `homelabk8s01-node-1` is Ready. Record how long each step took.
4. `make drill-down`, delete `.lab/etcd-recovery` and `.lab/recovery-credentials`, expire the silence and check every firing alert.

DaemonSets and anything else the restored scheduler places on the drill machine run with no way out: they do not use the proxy, and nothing else leaves the bridge.
