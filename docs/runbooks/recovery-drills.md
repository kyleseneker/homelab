# Recovery Drills

Drills rehearse the [disaster recovery](disaster-recovery.md) procedures on disposable machines behind the [drill fence](../infrastructure/drill-fence.md) ([ADR-037](../decisions/037-disposable-recovery-drills.md)). Each drill machine carries the hostname and address of the production node it stands in for, so restored certificates and manifests work unchanged. The fence keeps everything a drill restores away from production and the internet. Each drill pushes its result to the Pushgateway, and an [alert](../infrastructure/alerting.md#recovery-drills) fires when a kind of drill has not passed in 100 days.

## Machines

| Resource | Value |
|----------|-------|
| Terraform workspace | `kyleseneker/homelab-homelabrestore01`, one machine set per drill in `drills` |
| Template | Production's Packer template, which has no NIC so the drill identity can clone it without rights on `vmbr0` |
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

    Times are ISO 8601. The script port-forwards to the Pushgateway with the production kubeconfig. Use `--failed` for a drill that did not pass; the last success stays recorded. Add the results to the table below.
4. `make drill-down`, delete `.lab/etcd-recovery-<timestamp>`, the download and `.lab/recovery-credentials`, expire the silence and check every firing alert.

DaemonSets and anything else the restored scheduler places on the drill machine run with no way out: they do not use the proxy, and nothing else leaves the bridge.

## Results

The first control-plane drill restored recovery set `20261205-161328` on 2026-12-05 and passed. It took 14 min 41 s from the first command to the API serving the restored data, including about four minutes lost to the empty data directory.

| Step | Time |
|------|------|
| Create the machine (`make drill-up`) | 1 min 13 s |
| Fit it to the fence (`make drill-node`), then waiting for cloud-init | 5 min 23 s |
| Download, verify and unpack the recovery set | 13 s |
| Copy it to the node | 5 s |
| Restore the identity, start the kubelet, KMS plugin healthy | 15 s |
| Pull etcd, restore the snapshot, etcd healthy | 6 s |
| API server ready | 10 s |

| Check | Result |
|-------|--------|
| Data | Revision 253120383 restored as 1253120383, 254 MB |
| Secrets | `kms-providers` ok; all 80 Secrets in the snapshot listed without errors |
| Nodes | `homelabk8s01-node-1` Ready, its lease renewed by the drill's kubelet; the two workers kept their snapshot status |
| Containment | The proxy saw only the KMS plugin's calls to KMS; the caches served only the images the node ran |

The drill found five gaps in the procedure, all fixed in the runbook: files copied from a workstation kept its owner, the recovery directory needs a root shell, the template had no `crictl` (`k8s_prereqs` now installs it), the containerd configuration differs in schema version, and the restore's empty `/var/lib/etcd` hid the restored data from etcd, which then came up healthy and empty.
