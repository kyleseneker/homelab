# Metrics Server

Metrics Server collects CPU and memory usage from the kubelet on each node and serves it through the Kubernetes metrics API, for `kubectl top`, the Horizontal Pod Autoscaler and the VPA recommender.

## Details

| Field | Value |
|-------|-------|
| Chart | `metrics-server` |
| Repository | <https://kubernetes-sigs.github.io/metrics-server> |
| Version | 3.14.0 |
| Namespace | `kube-system` |

## Key Configuration

- **Extra args**: `--kubelet-insecure-tls`
- **PodDisruptionBudget**: `maxUnavailable: 1`
- **Resources**:
    - Requests: 50m CPU, 64Mi memory
    - Limits: 128Mi memory

!!! note "Insecure TLS Flag"
    The kubelets serve self-signed certificates, as kubeadm sets them up by default, and Metrics Server cannot verify them. `--kubelet-insecure-tls` skips that verification.

## Cluster Integration

Metrics Server serves only current usage. Prometheus ([kube-prometheus-stack](kube-prometheus-stack.md)) keeps the history and the dashboards.

## Upstream Documentation

<https://github.com/kubernetes-sigs/metrics-server>
