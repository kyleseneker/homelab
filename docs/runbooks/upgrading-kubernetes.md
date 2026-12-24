# Upgrading Kubernetes

Changing the version variables does not upgrade a running cluster. The bootstrap roles refuse to change the Kubernetes or containerd version on an initialized node, and the `k8s-upgrade.yml` playbook performs the staged upgrade. Upgrade one minor at a time in a maintenance window, the control plane first and then each worker. Update the repository pins and rebuild the Packer template only after the running cluster passes verification.

kubeadm does not skip minors. Pick each target patch from the [release history](https://kubernetes.io/releases/patch-releases/) and follow the [upstream upgrade procedure](https://kubernetes.io/docs/tasks/administer-cluster/kubeadm/kubeadm-upgrade/) for that minor.

## Current Platform

Production runs Kubernetes 1.35.10, set by `k8s_control_plane_version` in `ansible/group_vars/all/vars.yml`. Kubernetes 1.35 enters maintenance mode on 2026-12-28 and reaches end of life on 2027-02-28. [Phase 2.1](../roadmap/phase-2-kubernetes-hardening.md#21-upgrade-the-unsupported-platform) tracks the next step and what it waits on, such as Cilium and Kyverno support for the target minor.

## Before Each Minor Upgrade

- Confirm the live versions with `kubectl get nodes -o wide` and `kubectl version`. Do not infer them from Git.
- Rehearse the step on a drill cluster built at production's version, as the upgrade rehearsal in [ADR-037](../decisions/037-disposable-recovery-drills.md) describes. Drills build single machines today, and a full drill cluster is open work in [Phase 1.3](../roadmap/phase-1-foundations.md#13-run-recovery-drills-and-test-ups-shutdown).
- Verify that a recent off-host etcd snapshot, `/etc/kubernetes/pki` backup and application data backup can be restored. A completed Velero backup alone does not prove this. Follow [Backup and Restore](backup-and-restore.md), and take a verified stopped backup of the control-plane VM.
- Check the installed Cilium release's compatibility with both the current and the next Kubernetes minor, using the [Cilium compatibility documentation](https://docs.cilium.io/en/stable/network/kubernetes/compatibility/) for that release. Check Gateway API CRDs, containerd, Kyverno and the other admission webhooks too.
- Review the target release's urgent upgrade notes, removed APIs and [version skew rules](https://kubernetes.io/releases/version-skew-policy/).
- Find the target's etcd and pause images with `sudo kubeadm config images list --kubernetes-version v<target>`. When etcd moves to a new minor, meet that release's upgrade prerequisites first. Once every member runs the new minor, etcd cannot roll back to the old binary, and recovery means a snapshot restore or the stopped VM backup.
- Compare containerd's `sandbox` image in `/etc/containerd/config.toml` with the target's pause image. The Kubernetes upgrade does not change containerd's configuration.
- Check that each worker's Pods fit elsewhere. Draining one worker moves its Pods to the other worker and to workloads that tolerate the control plane. Compare CPU requests with allocatable capacity.
- Confirm no PodDisruptionBudget reports zero allowed disruptions in `kubectl get pdb -A`. The repository's PDBs use `maxUnavailable: 1`, because a single-replica PDB with `minAvailable: 1` blocks every drain. Resolve a blocking PDB before you start. Do not use `--disable-eviction` to get around it.
- Plan downtime for what cannot move. The GPU worker's workloads have nowhere else to run. Single-replica applications with `proxmox-lvm` volumes, Garage among them, stop for about a minute while their disks move to the other worker.
- Kyverno's admission controller runs one replica per node behind a fail-closed webhook. A drained node's replica stays Pending until the node returns, and the other two keep admitting Pods.
- Confirm `kms-providers` reports `ok` in `kubectl get --raw='/readyz?verbose'`. `kubeadm upgrade apply` regenerates the API server manifest from the stored cluster configuration, which carries the audit and Secret encryption settings. The KMS plugin is a separate static pod that the upgrade does not touch.
- Verify node readiness, Argo CD health, storage mounts and backup jobs.

## Run the Upgrade Playbook

After choosing an exact patch and verifying a recovery checkpoint, run the upgrade playbook:

```bash
cd ansible
ansible-playbook --vault-password-file ../.vault-password \
  -i inventory/homelabk8s01/hosts.yml playbooks/k8s-upgrade.yml \
  -e k8s_upgrade_version=<target> \
  -e '{"k8s_upgrade_backup_verified": true}' \
  --limit control_plane
```

The backup flag records a check the operator made. It does not create or verify backups.

Run the control-plane play on its own first, as above, and check it before rerunning with `--limit workers`. After the control-plane step:

- `kms-providers` still reports `ok` in `/readyz?verbose`.
- Every Cilium agent's backends for the cluster DNS Service match the `kube-dns` endpoints in `cilium-dbg service list`. Restart any agent that kept a deleted backend, because lookups it sends to that backend fail.

The role rejects skipped minors, downgrades and workers upgraded ahead of the API server. It upgrades the single control plane first and then each worker in turn. Each node drains through the eviction API, and a node that fails stays cordoned. The role skips the kube-proxy addon because Cilium replaces kube-proxy, never bypasses a PDB, and removes the previous minor's package repository once a node succeeds.

Argo CD can briefly report Applications as Unknown while the API server restarts or webhooks move during drains. They clear on the next reconcile.

An unjoined clone can take the inventory's version before it joins. An initialized node must use the upgrade playbook. The commands below are the same procedure, for diagnosis and manual recovery.

## Configure the Package Repository on Each Node

Select an exact patch and Debian package version for the **next** minor. Run this on the control plane first and later on each worker. Replace the values below before using them:

```bash
TARGET_MINOR='1.36'
TARGET_VERSION='1.36.REPLACE_ME'
TARGET_PACKAGE="${TARGET_VERSION}-1.1"

sudo install -d -m 0755 /etc/apt/keyrings
curl -fsSL "https://pkgs.k8s.io/core:/stable:/v${TARGET_MINOR}/deb/Release.key" \
  | sudo tee "/etc/apt/keyrings/kubernetes-v${TARGET_MINOR}.asc" >/dev/null
printf 'deb [signed-by=/etc/apt/keyrings/kubernetes-v%s.asc] https://pkgs.k8s.io/core:/stable:/v%s/deb/ /\n' \
  "$TARGET_MINOR" "$TARGET_MINOR" \
  | sudo tee /etc/apt/sources.list.d/kubernetes-upgrade.list
sudo apt-get update
apt-cache madison kubeadm
```

Verify `TARGET_PACKAGE` exists in the output, and update it if the published package suffix differs. The previous minor's repository can stay during the transition. Remove its entry after that minor upgrade completes.

## Upgrade the Control Plane

On the control plane:

```bash
sudo apt-mark unhold kubeadm
sudo apt-get install -y "kubeadm=${TARGET_PACKAGE}"
sudo apt-mark hold kubeadm
sudo kubeadm upgrade plan
sudo kubeadm upgrade apply "v${TARGET_VERSION}" --skip-phases=addon/kube-proxy
```

From the administrator machine, drain the control plane before upgrading its kubelet. The cluster has one control plane, so the API is only partly available during maintenance:

```bash
kubectl drain homelabk8s01-node-1 --ignore-daemonsets --delete-emptydir-data
```

On the control plane:

```bash
sudo apt-mark unhold kubelet kubectl
sudo apt-get install -y "kubelet=${TARGET_PACKAGE}" "kubectl=${TARGET_PACKAGE}"
sudo apt-mark hold kubelet kubectl
sudo systemctl daemon-reload
sudo systemctl restart kubelet
```

From the administrator machine:

```bash
kubectl uncordon homelabk8s01-node-1
kubectl wait --for=condition=Ready node/homelabk8s01-node-1 --timeout=300s
kubectl get --raw='/readyz?verbose'
```

## Upgrade Each Worker

Complete all steps and verify workloads on one worker before starting the next. From the administrator machine:

```bash
kubectl drain <node-name> --ignore-daemonsets --delete-emptydir-data
```

On that worker, configure the same target package repository and variables as above, then run:

```bash
sudo apt-mark unhold kubeadm
sudo apt-get install -y "kubeadm=${TARGET_PACKAGE}"
sudo apt-mark hold kubeadm
sudo kubeadm upgrade node
sudo apt-mark unhold kubelet kubectl
sudo apt-get install -y "kubelet=${TARGET_PACKAGE}" "kubectl=${TARGET_PACKAGE}"
sudo apt-mark hold kubelet kubectl
sudo systemctl daemon-reload
sudo systemctl restart kubelet
```

From the administrator machine:

```bash
kubectl uncordon <node-name>
kubectl wait --for=condition=Ready node/<node-name> --timeout=300s
```

## Verify and Record the Completed Step

Check node versions, system pods, Cilium status, DNS, Gateway routes, a GPU transcode, NFS access, Argo CD application health and a new backup. Confirm the etcd image kubeadm selected with `sudo kubeadm config images list --kubernetes-version v<version>`.

Then update the pins together:

- `k8s_control_plane_version`, `k8s_prereqs_version` and `k8s_prereqs_version_minor` in `ansible/group_vars/all/vars.yml` and in the `k8s_control_plane` and `k8s_prereqs` role defaults. CI renders and validates the manifests against the version in `vars.yml`.
- `k8s_version` and `k8s_version_minor` in `packer/k8s-node/variables.pkr.hcl` and `k8s-node.auto.pkrvars.hcl.example`, plus your ignored local variable file.
- The etcd image in `infrastructure/etcd-backup/cronjob.yml` and in the restore test's `cronjob-etcd.yml` and `cronjob-etcd-offsite.yml`. Renovate leaves this image alone because it follows kubeadm.
- The component pages that quote these versions, such as [etcd Backup](../infrastructure/etcd-backup.md).

Rebuild the template with `make packer-build` and boot-test a clone before using it for replacement nodes. The build refuses to run while VM `9000` exists, so back up and remove the old template first. Repeat the whole process for the next minor until you reach the destination.

## If an Upgrade Fails

Keep the affected node cordoned. Inspect `journalctl -u kubelet`, `kubectl get pods -n kube-system`, the Cilium logs and `/readyz?verbose`. Do not rerun the bootstrap playbook as an upgrade repair, and do not downgrade packages or etcd data blindly. Use the target release's kubeadm recovery guidance and the verified backups. Treat storage and PDB failures as maintenance problems, and do not force-delete stateful pods.

## Upgrade Cilium

Cilium upgrades only between consecutive minors, and its [upgrade guide](https://docs.cilium.io/en/v1.20/operations/upgrade/) requires the latest patch of the current minor first. `make cilium-upgrade` upgrades to `k8s_control_plane_cilium_version` from `ansible/group_vars/all/vars.yml` with the `cilium` CLI, then restarts the workloads.

Production's Cilium objects belong to the `cilium` field manager from `cilium install`. Never run `helm upgrade` against them. Helm 4's server-side apply conflicts with that field ownership, and even a failed attempt leaves `helm` as a co-owner of fields, which blocks the CLI's next apply until those `managedFields` entries are removed.

Before each hop:

1. Save the release values with `helm get values cilium -n kube-system -o yaml`. A release installed by `cilium install` includes values the CLI chose, such as `routingMode` and `cluster.name`.
2. Check the target's upgrade notes against the cluster, including the Gateway API CRD versions it requires. The CRDs come from `k8s/components/gateway-api`. Upgrade them one minor at a time ahead of Cilium, and keep every version the running release requires ([Cilium Gateway](../infrastructure/cilium-gateway.md)).
3. Run the pre-flight check. Pass the API server address because kube-proxy is absent. Wait until its DaemonSet matches the agent count and its validator Deployment is ready, then delete it:

    ```bash
    helm template cilium cilium --repo https://helm.cilium.io --version <target> \
      --namespace kube-system --set preflight.enabled=true --set agent=false \
      --set operator.enabled=false --set k8sServiceHost=<api-ip> --set k8sServicePort=6443 \
      > preflight.yaml
    ```

4. Preview the result with `--dry-run-helm-values`, then upgrade. `make cilium-upgrade` runs the same command:

    ```bash
    KUBECONFIG=kubeconfig cilium upgrade --version <target> \
      --values ansible/roles/k8s_control_plane/files/cilium-values.yml \
      --set k8sServiceHost=192.168.10.50 --set k8sServicePort=6443 \
      --set upgradeCompatibility=1.19
    ```

    `upgradeCompatibility` names the Cilium minor whose defaults the running configuration uses. Production's configuration uses 1.19 defaults, so it stays `1.19` (`CILIUM_UPGRADE_COMPAT` in the Makefile). With Gateway API enabled, the 1.20 chart forces `bpf-lb-sock-hostns-only` and `bpf-lb-algorithm-annotation` to `true`, so socket load balancing covers only the host namespace. A failed apply can leave earlier objects updated, so compare the workload images with the Helm history after any failed run.

5. Wait for the `cilium`, `cilium-envoy` and `cilium-operator` rollouts. The workloads carry no ConfigMap checksum, so after a `cilium-config` change restart all three, as `make cilium-upgrade` does, and confirm `cilium_drift_checker_config_delta` in `cilium-dbg metrics list` is 0. Check `cilium-dbg status`, cross-node Service traffic, DNS and policy enforcement before the next hop. Upstream does not test Cilium with Multus, so run the [Multus checks](../infrastructure/multus.md#operations) and confirm Home Assistant's VLAN 20 attachment still comes up.

Roll back one minor at a time with `cilium upgrade --version <previous>`. Before rolling back to 1.19, pause the `gateway-api` Application and remove the TLSRoute CRD. Cilium 1.19 detects TLSRoute by version name without checking that the version is served, and the v1.6 CRD still lists an unserved `v1alpha2`, so a 1.19 operator would watch an API the server does not serve.

## Upgrade containerd

Every node holds `containerd.io` at `k8s_prereqs_containerd_version`, and the bootstrap role refuses to change an initialized node's runtime. Check the [containerd support table](https://github.com/containerd/containerd/blob/main/RELEASES.md) against both the current and the next Kubernetes minor. Then upgrade one minor at a time with the rolling playbook, control plane first:

```bash
cd ansible
ansible-playbook --vault-password-file ../.vault-password \
  -i inventory/homelabk8s01/hosts.yml playbooks/containerd-upgrade.yml \
  -e containerd_upgrade_version=<target>
```

The role rejects skipped minors and downgrades. It drains each node through the eviction API, installs and holds the target package while keeping the existing `config.toml`, and restarts containerd and kubelet. It uncordons a node only after it reports the target runtime and Ready, and a failed node stays cordoned. Then update `k8s_prereqs_containerd_version` in `ansible/group_vars/all/vars.yml` and the `k8s_prereqs` role defaults, and rebuild the Packer template.
