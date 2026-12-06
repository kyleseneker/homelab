# Vertical Pod Autoscaler (VPA)

The Vertical Pod Autoscaler analyzes pod resource usage over time and recommends CPU and memory requests. It runs in recommend-only mode and never changes a pod.

## Details

| Field | Value |
|-------|-------|
| Chart | `vertical-pod-autoscaler` |
| Repository | <https://kubernetes.github.io/autoscaler> |
| Version | 0.11.0 |
| Namespace | `kube-system` |

## Key Configuration

- **Mode**: Recommend-only. The updater and admission controller are disabled, and only the recommender runs.
- **Replicas**: 1, with a `maxUnavailable: 1` PodDisruptionBudget
- **Resources**:
    - Requests: 25m CPU, 64Mi memory
    - Limits: 256Mi memory

### How Recommendations Work

The recommender watches pods that have a corresponding `VerticalPodAutoscaler` CR and:

1. Collects CPU and memory usage from the Metrics API.
2. Computes target, lower bound and upper bound recommendations from usage percentiles.
3. Writes them to the VPA object's `.status.recommendation` field, where Goldilocks reads them. No custom recommendation metrics are configured.

Recommendations settle after several hours of usage data. Treat early values as preliminary.

### Version Hold

Renovate holds the chart below 0.12. Chart 0.12 removes the `namespaces` get/list permission that the 1.7 recommender still uses to clean up checkpoints of deleted VPAs, and VPA 1.8 (chart 0.13 and later) supports only Kubernetes 1.36 and newer. Lift the cap after the cluster reaches 1.36, stepping one chart minor at a time.

## VPA CR Lifecycle

Nobody writes VPA CRs by hand. [Goldilocks](goldilocks.md) creates and manages one, with `updateMode: "Off"`, for every Deployment and StatefulSet in the cluster.

## Applying Recommendations

Recommendations are advisory. To act on them:

1. Check the Goldilocks dashboard or inspect `kubectl get vpa -A -o yaml`
2. Compare the VPA target with the current request in the workload's `values.yml`
3. Update the manifest and let Argo CD sync the change

## Upstream Documentation

<https://github.com/kubernetes/autoscaler/tree/master/vertical-pod-autoscaler>
