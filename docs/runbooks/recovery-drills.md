# Recovery Drills

Drills rehearse the [disaster recovery](disaster-recovery.md) procedures on disposable machines behind the [drill fence](../infrastructure/drill-fence.md) ([ADR-037](../decisions/037-disposable-recovery-drills.md)). Each drill machine carries the hostname and address of the production node it stands in for, so restored certificates and manifests work unchanged. The fence keeps everything a drill restores away from production and the internet. Each drill pushes its result to the Pushgateway, and an [alert](../infrastructure/alerting.md#recovery-drills) fires when a kind of drill has not passed in 100 days.

## Machines

| Resource | Value |
|----------|-------|
| Terraform workspace | `kyleseneker/homelab-drills`, one machine set per drill in `drills` |
| Template | Production's Packer template, which has no NIC so the drill identity can clone it without rights on `vmbr0` |
| VM IDs | 310 to 319 |
| Proxmox identity | `drill@pve`, limited to those VMs, the template, `vmbr1`, VM storage and read-only node status; `make drill-access` creates it and its API token |
| Drill addresses | `172.26.0.0/24` on `vmbr1`, from `172.26.0.20` |
| Administrator | `drill`, key in `.lab/id_ed25519`, through the Proxmox host |
| Ansible inventory | `ansible/inventory/drill`; its host names differ from production's, so the two never merge |

`make drill-up DRILL=<name>` creates a drill's machines and `make drill-down` destroys them. Proxmox removes a VM's permissions when the VM is deleted, so `make drill-up` restores the identity's permissions first. Machines do not start with Proxmox. `make drill-node` fits them to the fence: production's address beside the drill address, containerd pulling through the registry caches, the host's time server and the apt proxy. It refuses any machine whose address and gateway are not the fence's.

## Before a Drill

1. `make drill-fence-check` passes.
2. A drill machine takes memory that production's VMs already hold, so the host runs above 90% during a drill. Silence `HighNodeMemory` for the host for the drill's length.
3. [Export the AWS credentials](disaster-recovery.md#recover-aws-credentials-from-hcp-terraform) to `.lab/recovery-credentials`, as an outage would need.

## Control-Plane Drill

Rehearses [Lost Control-Plane Node](disaster-recovery.md#lost-control-plane-node) on one machine. It takes roughly ten to fifteen minutes from the first command to the API serving the restored data, most of it creating the machine and fitting it to the fence.

1. `make drill-up` and `make drill-node`. Machines from production's template have no apt mirror to reach, so cloud-init's first-boot upgrade keeps trying for about six minutes in the background. Nothing in a drill waits for it.
2. Follow the procedure from its step 2, with these differences:
    - Step 3 copies through the host:

        ```bash
        tar -C .lab/etcd-recovery-<timestamp> -cf - . | make -s drill-ssh \
          CMD='sudo install -d -m 0700 /var/tmp/etcd-recovery && sudo tar --no-same-owner -C /var/tmp/etcd-recovery -xf -'
        ```

        `make drill-ssh` opens a shell for the steps on the node.

    - Between steps 4 and 5, `make drill-node TAGS=drill_kms_proxy` sends the restored KMS plugin through the fence's proxy, the only change a drill makes to production's configuration.
    - The containerd comparison in step 4 also shows the drill's `config_path`.
    - Pull the etcd image with `ctr -n k8s.io images pull --hosts-dir /etc/containerd/certs.d "$ETCD_IMAGE"`, so `ctr` uses the caches too.
3. The drill passes when `kms-providers` reports `ok`, the Secret count matches production's apart from changes since the snapshot, the nodes show their original ages, and `homelabk8s01-node-1` is Ready. A drill that found a wrong step passes only once the runbook is fixed. Push the result, with how long each phase took in seconds:

    ```bash
    python3 scripts/drill-report.py control-plane --passed \
      --started <first command> --finished <API ready> \
      --phase machine=<s> --phase fence=<s> --phase recovery-set=<s> --phase copy=<s> \
      --phase identity=<s> --phase etcd=<s> --phase api=<s>
    ```

    Times are ISO 8601. The script port-forwards to the Pushgateway with the production kubeconfig. Use `--failed` for a drill that did not pass; the last success stays recorded. The Pushgateway keeps results on its own volume, which Velero backs up with `monitoring`.
4. `make drill-down`, delete `.lab/etcd-recovery-<timestamp>`, the download and `.lab/recovery-credentials`, expire the silence and check every firing alert.

DaemonSets and anything else the restored scheduler places on the drill machine run with no way out. They do not use the proxy, and nothing else leaves the bridge.

## Last Passed

Replace a kind's row after each pass. If the Pushgateway loses its volume, push these again with `scripts/drill-report.py`.

| Drill | Passed | Recovery set | Total time |
|-------|--------|--------------|------------|
| control-plane | 2026-12-05 | `20261205-161328` | 14 min 41 s |
