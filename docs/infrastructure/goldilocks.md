# Goldilocks

Goldilocks creates a VPA object for every workload in the cluster and serves a dashboard of the right-sizing recommendations. The [VPA recommender](vpa.md) computes them.

## Details

| Field | Value |
|-------|-------|
| Chart | `goldilocks` |
| Repository | <https://charts.fairwinds.com/stable> |
| Version | 11.3.2 |
| Namespace | `goldilocks` |

## Key Configuration

- **Auto-discovery**: `on-by-default: true`, so the controller watches every namespace without per-namespace labels
- **Excluded namespaces**: `kube-node-lease`, `kube-public`
- **Dashboard**: One replica
- **VPA sub-chart**: Disabled (`vpa.enabled: false`). VPA comes from the SIG Autoscaling chart as its own Application.

### Resources

| Component | CPU Request | Memory Request | CPU Limit | Memory Limit |
|-----------|-------------|----------------|-----------|--------------|
| Controller | 25m | 128Mi | 500m | 512Mi |
| Dashboard | 15m | 64Mi | 50m | 128Mi |

## How It Works

1. The controller watches every namespace except the excluded ones for Deployments and StatefulSets.
2. For each workload it creates a `VerticalPodAutoscaler` CR with `updateMode: "Off"`.
3. The VPA recommender picks up these CRs and computes recommendations.
4. The dashboard shows the recommendations per namespace and per workload.

When workloads are added or removed, Goldilocks creates or deletes their VPA CRs.

## Accessing the Dashboard

The dashboard is at `https://goldilocks.home.seneker.io`, behind the Authentik proxy outpost ([Authentik](authentik.md#proxy-authentication)).

## Cluster Integration

Goldilocks needs the VPA recommender. It does not need the VPA updater or admission controller.

The VPA CRs the controller creates are cluster state, not tracked in Git. If Goldilocks is uninstalled, its VPA CRs are garbage collected.

## Upstream Documentation

<https://goldilocks.docs.fairwinds.com/>
