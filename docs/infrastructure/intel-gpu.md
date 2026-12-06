# Intel GPU (Operator + Plugin)

The Intel GPU stack advertises the passed-through iGPU to Kubernetes, so Jellyfin and Tdarr can transcode video in hardware.

## Details

| Field | Value |
|-------|-------|
| Charts | `intel-device-plugins-operator`, `intel-device-plugins-gpu` |
| Repository | <https://intel.github.io/helm-charts> |
| Version | 0.37.3 (both) |
| Namespace | `intel-gpu-operator` (CreateNamespace=true) |

## Key Configuration

The stack is split into two Argo CD Applications:

### Intel Device Plugins Operator

Installs the operator that manages the GPU device plugin. Both Applications use `SkipDryRunOnMissingResource=true` and the ApplicationSet's retry policy, because the plugin's custom resource needs the operator's CRDs first.

### Intel Device Plugins GPU

Deploys the `GpuDevicePlugin` custom resource that the operator reconciles into a DaemonSet.

- **sharedDevNum**: `5`, so up to five pods share the GPU at once.
- **nodeFeatureRule**: `false`
- **Diff handling**: Server-side diff includes mutation webhooks for this Application. The `GpuDevicePlugin.spec` is not ignored, so image, sharing and scheduling changes stay visible to GitOps. The operator defaults a missing image and reconciles a DaemonSet. It does not own other changes to the CR spec.

The operator and the plugin DaemonSet run under their own ServiceAccounts (`inteldeviceplugins-controller-manager` and `inteldeviceplugins-plugin`). Monitoring is exposed as a single `gpu.intel.com/monitoring` resource; no workload requests it.

### Upgrade Notes

- **Removed webhook entries:** cert-manager's cainjector co-owns the `caBundle` of every entry in the operator's webhook configurations. When a chart release drops an entry, Argo's server-side apply cannot remove it and the sync fails with `webhooks[N].sideEffects: Required value`. Remove the dropped entries from the live configurations with a JSON patch, then let Argo retry.
- **Removed CRDs:** Argo applies the chart's CRDs without tracking them, so CRDs a release drops are not pruned. Delete them by hand once no custom resources use them.
- **Changed plugin host paths:** the operator updates an existing plugin DaemonSet's volumes and mounts along with its image and args. When a release changes the plugin's host paths, update the `baseline-intel-gpu-plugin` Kyverno exception in the same change. Kyverno's `disallow-host-path` policy denies pods with paths the exception does not list, so the rolled plugin never starts and `gpu.intel.com/i915` allocatable drops to 0.

## Cluster Integration

Applications that require GPU access are configured with:

```yaml
nodeSelector:
  gpu: intel
resources:
  limits:
    gpu.intel.com/i915: "1"
```

The device plugin injects the allocated device into the container. The resource limit is the allocation boundary, so a `/dev/dri` hostPath is not how a workload requests a GPU. Confirm the worker carries the labels the plugin and the workload select.

!!! note "PCI Passthrough"
    Terraform passes the physical iGPU through to the worker VM tagged `gpu`. Its `pci_mappings` entry in `terraform/hosts/homelabk8s01/terraform.tfvars` names the Proxmox PCI device mapping `igpu`. The Intel GPU plugin only advertises the device inside the cluster.

## Upstream Documentation

<https://github.com/intel/intel-device-plugins-for-kubernetes>
