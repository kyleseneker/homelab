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
| Ansible inventory | `ansible/inventory/drill/<drill>.yml`; host names differ from production's, so the two never merge |
| Site machine | `drill-site` in the rebuild drill, at `172.26.0.30` with the NAS's address `192.168.10.10` and the gateway's `192.168.10.1` |

`make drill-up DRILL=<name>` creates a drill's machines and `make drill-down` destroys them. Proxmox removes a VM's permissions when the VM is deleted, so `make drill-up` restores the identity's permissions first. Machines do not start with Proxmox. `make drill-node DRILL=<name>` fits them to the fence: production's address beside the drill address, the kubelet registering with production's address, containerd pulling through the registry caches, the host's time server and the apt proxy. It refuses any machine whose address and gateway are not the fence's.

## Before a Drill

1. `make drill-fence-check` passes.
2. A drill machine takes memory that production's VMs already hold, so the host runs above 90% during a drill. Silence `HighNodeMemory` for the host for the drill's length.
3. [Export the AWS credentials](disaster-recovery.md#recover-aws-credentials-from-hcp-terraform) to `.lab/recovery-credentials`, as an outage would need. The export includes `drill-reader.credentials`, which can only read the Velero and Vault offsite backups.

## Control-Plane Drill

Rehearses [Lost Control-Plane Node](disaster-recovery.md#lost-control-plane-node) on one machine. It takes roughly ten to fifteen minutes from the first command to the API serving the restored data, most of it creating the machine and fitting it to the fence.

1. `make drill-up` and `make drill-node`. Cloud-init's first-boot upgrade has no way out until `drill-node` sets the apt proxy, so `drill-node` waits for it to finish before handing the machine over, about two minutes.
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

## Rebuild Drill

Rehearses [Complete Cluster Rebuild](disaster-recovery.md#complete-cluster-rebuild) on fresh copies of production's three nodes, from the offsite copies alone. Its machines take about 23 GB of memory, most of what the host has beside production.

The site machine stands in for what production reaches outside the cluster, at production's addresses: an empty NFS share at the NAS's address and path, DNS that answers production's names with the Gateway's address and nothing else, and an S3 bucket with production's bucket name. `make drill-node` starts them. Production's iGPU stays with production, so `make drill-gpu` labels the drill's node-3 like production's and advertises its GPU slots; Jellyfin and Tdarr schedule unchanged and transcode in software.

1. `make drill-up DRILL=rebuild` and `make drill-node DRILL=rebuild`.
2. Follow the procedure, with these differences:
    - Step 1 is `make drill-cluster`, which runs production's cluster playbook on the drill inventory. Then start `make drill-tunnel` in its own terminal, run `make drill-kubeconfig` and `make drill-gpu`, and point `KUBECONFIG` at `.lab/kubeconfig` for every later command.
    - Step 2 uses the site's empty share as the replacement NFS storage.
    - Before step 4, `make drill-copy` copies the Velero offsite backups onto the site's bucket with the read-only drill user. Step 4 is `make drill-bootstrap`. It applies production's ApplicationSet with the overlay in `k8s/drills`, which sends Argo CD and Vault through the fence's proxy and points the offsite location at the site's bucket, read-only. The overlay leaves out the [Proxmox CSI](../infrastructure/proxmox-csi.md) plugin, which the fence keeps from the Proxmox API, and serves its `proxmox-lvm` class from `local-path`.
    - Step 3 creates the site bucket's credential in place of `velero-offsite-credentials`, so production's writable key never reaches the drill:

        ```bash
        kubectl create secret generic drill-offsite-copy -n backups \
          --from-file=cloud=.lab/drill-site-s3.credentials
        ```

    - Step 5 downloads the snapshot with `AWS_SHARED_CREDENTIALS_FILE=.lab/recovery-credentials/drill-reader.credentials`.
3. Apply [ADR-034](../decisions/034-restore-testing.md)'s checks to the backups the drill recovered from with `kubectl -n backups create job --from=cronjob/restore-test-offsite drill-check`. The result goes to the drill's own Pushgateway.
4. Restore Authentik and one media application in place, as step 7 of the procedure describes.
5. The drill passes when Vault reports its original cluster ID unsealed, the check job passes, the in-place restore works, and every Application is Synced and Healthy apart from what needs a path the fence withholds: certificate renewal, Slack, the heartbeat, the VPN, Recyclarr's guide sync and the UniFi, UPS and NAS exporters. Tier 1 must serve again within 4 hours of the start and tier 2 within a day, the site-loss objectives of [ADR-041](../decisions/041-recovery-objectives.md). Tier 1 is back when Vault is unsealed and Authentik runs on its restored database, and tier 2 when the check job and the in-place application restore have both passed. A drill that found a wrong step passes only once the runbook is fixed. Push the result with a phase for each step and the time each tier came back:

    ```bash
    python3 scripts/drill-report.py rebuild --passed \
      --started <first command> --finished <last check> \
      --phase machine=<s> ... --tier 1=<time> --tier 2=<time>
    ```

6. `make drill-down`, delete `.lab/recovery-credentials` and the Vault snapshot, expire the silence and check every firing alert.

## Last Passed

Replace a kind's row after each pass. If the Pushgateway loses its volume, push these again with `scripts/drill-report.py`.

| Drill | Passed | Recovery set | Total time |
|-------|--------|--------------|------------|
| control-plane | 2026-12-05 | `20261205-161328` | 14 min 41 s |
| rebuild | 2026-12-20 | `velero-weekly-offsite-20261220050023` | 1 h 51 min 44 s |
