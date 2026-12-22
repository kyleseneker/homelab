# Kyverno

Kyverno is a Kubernetes-native policy engine. Its controllers in the `kyverno` namespace evaluate admission policies against API requests, scan existing resources and run cleanup policies ([ADR-014](../decisions/014-kyverno-policy-engine.md)).

## Details

| Field | Value |
|-------|-------|
| Chart | `kyverno` |
| Repository | <https://kyverno.github.io/kyverno/> |
| Version | 3.9.2 |
| Namespace | `kyverno` |

## Key Configuration

- **Admission Controller**: 3 replicas, one per node including the control plane, with a `maxUnavailable: 1` PDB. Required anti-affinity keeps a drained node's replica Pending until that node returns, so the fail-closed webhook keeps two replicas through each drain and the spread restores itself. Rollouts replace pods in place (`maxSurge: 0`) because no node has room for a surge replica.
- **Resources** per pod, with no CPU limits:

    | Controller | CPU Request | Memory Request | Memory Limit |
    |------------|-------------|----------------|--------------|
    | Admission (each of 3) | 100m | 128Mi | 384Mi |
    | Background | 50m | 64Mi | 192Mi |
    | Cleanup | 50m | 64Mi | 128Mi |
    | Reports | 50m | 64Mi | 192Mi |

- **Validation mode**: Enforce, so non-compliant pods are rejected at admission
- **Policy exceptions**: Enabled and honored only in the `kyverno` namespace (`features.policyExceptions`), which only cluster administrators write. A workload's own namespace cannot grant it an exception.

## Policies

Admission policies are `ValidatingPolicy` resources (`policies.kyverno.io/v1`) in a separate Argo CD Application, `kyverno-policies`, from `k8s/components/kyverno-policies`. It also holds the [cleanup policy](#cleanup). Every admission policy uses `validationActions: [Deny]` with `failurePolicy: Fail`, so non-compliant pods are rejected and the webhook fails closed.

Each policy autogenerates rules for DaemonSets, Deployments, Jobs, CronJobs, ReplicaSets, ReplicationControllers and StatefulSets, so a non-compliant controller is rejected before it creates Pods. Exact namespace exclusions use `matchConstraints.namespaceSelector`. `cilium-test-*` is matched through `namespaceObject`, because autogen rewrites `object.metadata` for controllers. A ValidatingPolicy also denies updates to objects that already violate it, so fix existing violations before tightening a policy.

| Policy | What It Checks | Excluded Namespaces |
|--------|----------------|---------------------|
| `require-resource-limits` | All containers have CPU and memory limits | backups |
| `require-run-as-nonroot` | Containers set `runAsNonRoot: true` | auth, backups, intel-gpu-operator, media, restore-sandbox, monitoring, nfs-provisioner, proxmox-csi |
| `require-readonly-rootfs` | Containers set `readOnlyRootFilesystem: true` | auth, backups, media, restore-sandbox, monitoring, nfs-provisioner, proxmox-csi |
| `disallow-latest-tag` | Images use a non-latest tag or SHA-256 digest | |
| `require-labels` | Pods have the `app.kubernetes.io/name` label | backups, intel-gpu-operator, nfs-provisioner |

These five policies also exclude the base system namespaces: kube-system, kyverno, argocd, and cilium-test-*.

Image tags and security contexts are checked on regular, init and ephemeral containers. Resource limits apply to regular and init containers, because Kubernetes does not permit resources on ephemeral containers. A namespace exclusion also exempts unrelated workloads in that namespace. Narrow the exclusions after an audit of the rendered workloads.

### Cleanup

`cleanup-rejected-pods`, a `DeletingPolicy`, deletes `Failed` pods whose reason is `UnexpectedAdmissionError` every hour. After a node-3 restart, the kubelet re-admits Jellyfin and Tdarr before the Intel GPU plugin registers `gpu.intel.com/i915` again. Those pods are rejected while their replacements start normally, and Kubernetes keeps failed pods until 12,500 accumulate. The cleanup controller's cluster role gets `delete`, `list` and `watch` on pods through `cleanupController.rbac.clusterRole.extraResources`.

### Namespace Exclusions

The five policies above exclude namespaces where compliance is not feasible:

- **media, auth**: linuxserver and Authentik images need root and writable root filesystems (s6-overlay init system)
- **restore-sandbox**: shares `media`'s exemptions, so the [restore test](restore-test.md) runs restored applications as production does
- **backups**: Velero creates backup, restore and maintenance pods with specs this repository does not control
- **intel-gpu-operator**: the GPU device plugin DaemonSet needs host-level access
- **monitoring**: Alloy needs root to read host log files
- **nfs-provisioner**: needs host-level access for NFS mounts
- **proxmox-csi**: the [Proxmox CSI](proxmox-csi.md) node plugin runs as root with a writable root filesystem to format and mount disks

### Pod Security Baseline

Seven policies enforce the Pod Security baseline. They exclude only `kube-system`, which holds the control plane and Cilium, and `cilium-test-*`.

| Policy | What It Denies |
|--------|----------------|
| `disallow-privileged-containers` | `privileged: true` or a non-default `procMount` |
| `disallow-host-namespaces` | `hostNetwork`, `hostPID` or `hostIPC` |
| `disallow-host-ports` | Container host ports, including the ports a `hostNetwork` pod declares |
| `disallow-host-path` | `hostPath` volumes |
| `restrict-capabilities` | Added capabilities beyond the baseline set |
| `restrict-sysctls` | Sysctls outside the baseline's safe set |
| `restrict-security-profiles` | Unconfined seccomp or AppArmor, and SELinux options other than the container types |

Namespaces are not excluded from these controls, because one workload that needs host access would exempt every other workload sharing its namespace. A workload that needs one gets a `PolicyException` in `baseline-exceptions.yml` instead. The exception lists exactly the values the workload uses in `allowedValues`, and the policy reads them through `exceptions.allowedValues`. Anything else is still denied. `disallow-host-path` also accepts a `prefix:<directory>/` value for a workload whose paths differ per pod. It admits paths below that directory, but not the directory itself or a path containing `..`. Other values, including a path with a trailing slash, match exactly. `disallow-privileged-containers` admits a privileged container only by name, through a `privileged:<container>` value.

Exceptions match the namespace and a label of the pod template, usually its name label, whether the admitted object is the Pod, its controller or a CronJob. Pods a controller creates have no name at admission, so exceptions cannot match names. Velero's hosting pods are the one case that can match on a name. Node-agent creates each one directly, names it after its PodVolumeBackup or PodVolumeRestore and sets the same name in a label, so their exception requires a bare Pod whose label equals its name.

Kyverno 1.20.0 also applies autogen's `object.spec` rewrite to exception conditions. It rewrites these controller paths a second time and denies every controller an exception covers ([kyverno#18675](https://github.com/kyverno/kyverno/issues/18675)). The fix ships in 1.20.1, and Renovate skips chart 3.10.0.

| Workload | Namespace | Allowed |
|----------|-----------|---------|
| Jellyfin, Tdarr | `media` | `hostPath` `/dev/dri` |
| Gluetun (`downloads`) | `media` | `NET_ADMIN`, sysctl `net.ipv4.conf.all.src_valid_mark` |
| Velero node-agent | `backups` | `hostPath` `/var/lib/kubelet/pods`, `/var/lib/kubelet/plugins` |
| Velero pod volume backup/restore hosting pods | `backups` | `hostPath` below `/var/lib/kubelet/pods/` for the volume each pod copies, plus node-agent's `/var/lib/kubelet/pods` and `/var/lib/kubelet/plugins`, which every hosting pod inherits |
| etcd-backup | `backups` | `hostPath` for etcd's PKI and the control-plane configuration |
| Intel GPU plugin | `intel-gpu-operator` | `hostPath` for the device nodes and kubelet plugin sockets; SELinux type `container_device_plugin_t` |
| Alloy | `monitoring` | `hostPath` `/var/log/kubernetes/audit`, `/var/lib/alloy` |
| node-exporter | `monitoring` | `hostNetwork`, `hostPID`, host port 9100, `hostPath` `/`, `/proc`, `/sys` |
| Proxmox CSI node plugin (`app.kubernetes.io/component: node`) | `proxmox-csi` | Privileged `proxmox-csi-plugin-node` container, `SYS_ADMIN`, `hostPath` `/var/lib/kubelet`, the plugin's socket and registration directories under it, `/dev` and `/sys` |

Drill clusters add exceptions for the local-path provisioner's helper pods, which serve the `proxmox-lvm` class there ([Recovery Drills](../runbooks/recovery-drills.md#rebuild-drill)). They live with the provisioner in `k8s/drills/local-path-provisioner`, not in production's policies.

A new workload that needs host access needs its exception before it deploys. An exception trusts its label within its namespace, so any pod there with that label receives the exception's values. `kubectl debug node/<node>` creates a pod with the host's namespaces and root filesystem, so run it in `kube-system` with `kubectl debug -n kube-system node/<node> -it --image=<image>`.

### Multus

Four policies guard Multus ([ADR-028](../decisions/028-multus-iot-attachments.md)); see [Multus](multus.md#admission) for their rules. Three set `autogen.validatingAdmissionPolicy.enabled`, so Kyverno generates them as native `ValidatingAdmissionPolicy` objects that the API server enforces in every namespace, including `kube-system`. Kyverno's own webhooks exclude `kube-system` through the chart's `config.webhooks` and `resourceFilters`; the native policies avoid a fail-closed webhook in the path of Cilium's and Multus's pods. Kyverno skips that generation for a policy with pod-controller autogen, so the two pod policies set `autogen.podControllers.controllers: []`; a controller's pods are still checked as they are created.

### Local Regression Checks

| Suite | Covers |
|-------|--------|
| `tests/kyverno/container-security` | Valid pods, denied init and ephemeral container bypasses, an image registry port that must not be mistaken for an image tag, and the `app.kubernetes.io/name` label |
| `tests/kyverno/multus` | The default-network and attachment-request policies |
| `tests/kyverno/restore-test` | The [restore test](restore-test.md#safeguards)'s Restore guard, namespace, pod and Arrchitect limits, and the sandbox's Arrchitect refusal, each evaluated as the harness ServiceAccount |
| `tests/kyverno/pod-security-baseline` | Each baseline control and the exceptions. An exempted workload passes only with its listed values, in its namespace and under its label, and the same request fails anywhere else |

Model an exception's test pods on what the workload actually creates, not only its controller. The Velero cases use the hosting pod's full volume list: the per-volume path node-agent logs, plus every volume it inherits from the node-agent DaemonSet. An exception that covers node-agent alone lets every pod volume backup fail at admission. The CronJob, Deployment and DaemonSet cases label only their pod templates, so they fail if an exception stops reaching a controller's template. Before relying on a new exception, server-side dry-run a pod of that exact shape (`kubectl create --dry-run=server`). That runs Kyverno's admission check without creating anything.

CI runs the suites with the Kyverno CLI version pinned in `.github/workflows/validate.yml`, which matches the chart's app version. Locally:

```bash
kyverno test tests/kyverno
```

Before enabling stronger checks, also apply the policies locally to the rendered workload manifests with their destination namespaces. Include init containers from dependency charts, or admission failures can block upgrades. Helm test hooks are a separate concern.

### Checking Policy Reports

To see which workloads violate policies (background scan results):

```bash
kubectl get policyreport -A
```

## Network Policies

Kyverno has its own CiliumNetworkPolicy rules:

- **Ingress**: from `cluster`, `kube-apiserver` and `host`, which webhook calls need. `world` is denied cluster-wide.
- **Egress**: DNS, the same namespace and `kube-apiserver` only

## Architecture

Kyverno deploys four controllers:

| Controller | Purpose |
|------------|---------|
| Admission Controller | Intercepts API requests and evaluates policies |
| Background Controller | Scans existing resources against policies |
| Cleanup Controller | Runs `DeletingPolicy` schedules and cleanup TTLs |
| Reports Controller | Generates and manages policy reports |

The reports controller needs read access to every resource a policy matches, and Kyverno can't grant that to itself. Cluster-scoped resources and CRDs a policy matches go in `reportsController.rbac.clusterRole.extraResources`. A policy missing one shows `RBACPermissionsGranted=False` and never reports Ready, which Argo CD treats as Degraded.

## Upstream Documentation

<https://kyverno.io/docs/>
