# Reloader

Reloader watches the ConfigMaps and Secrets that Deployments, StatefulSets and DaemonSets reference, and rolls those workloads when they change.

## Details

| Field | Value |
|-------|-------|
| Chart | `reloader` |
| Repository | <https://stakater.github.io/stakater-charts> |
| Version | 2.2.21 |
| Namespace | `kube-system` |

## Key Configuration

- **watchGlobally**: `true`, so it watches every namespace
- **PodDisruptionBudget**: `maxUnavailable: 1`
- **Resources**:
    - Requests: 25m CPU, 32Mi memory
    - Limits: 128Mi memory

## How It Works

When a ConfigMap or Secret changes, Reloader rolls each opted-in workload that references it. With External Secrets, a value changed in Vault reaches the K8s Secret at the next refresh, and Reloader then restarts the pods that read it.

`watchGlobally` sets the namespace scope only. A workload opts in with `reloader.stakater.com/auto: "true"` or a specific Secret or ConfigMap reload annotation, because `autoReloadAll` is off. Authentik, its LDAP outpost, unpoller, Homepage, Home Assistant and several media apps opt in. A workload without the annotation needs an explicit rollout after a credential rotation. Check the annotation on the rendered Deployment or StatefulSet, since a chart value may not reach it.

## Upstream Documentation

<https://github.com/stakater/Reloader>
