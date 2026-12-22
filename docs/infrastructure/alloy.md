# Alloy

Alloy is a telemetry collector. It runs as a DaemonSet, collects pod logs from every node and ships them to [Loki](loki.md).

## Details

| Field | Value |
|-------|-------|
| Chart | `alloy` |
| Repository | <https://grafana.github.io/helm-charts> |
| Version | 1.17.0 |
| Namespace | `monitoring` (CreateNamespace=true) |

## Key Configuration

- **Controller type**: `DaemonSet`, one instance per node. A toleration runs it on the control-plane node too.
- **Resources**:
    - Requests: 50m CPU, 64Mi memory
    - Limits: 200m CPU, 192Mi memory

### Pod Log Collection Pipeline

Alloy is configured with the following pipeline stages for pod logs:

1. **discovery.kubernetes "pods"** selects pods whose `spec.nodeName` equals the chart's downward-API `HOSTNAME` environment variable. Each instance discovers only its own node. Without this filter every instance would stream every pod's logs.
2. **discovery.relabel** attaches the `namespace`, `pod`, `container` and `node` labels, and `service_name` from the pod's `app.kubernetes.io/name` label.
3. **loki.source.kubernetes** streams container logs through the Kubernetes API (`pods/log`). It does not mount container log files.
4. **loki.write** pushes log entries to Loki at `http://loki.monitoring.svc.cluster.local:3100/loki/api/v1/push`.

### Audit Log Collection Pipeline

Alloy also collects Kubernetes API server audit logs from the host filesystem:

1. **local.file_match "audit_logs"** watches `/var/log/kubernetes/audit/audit.log` on the host, mounted read-only.
2. **loki.source.file** tails the matched audit log file.
3. **loki.process** parses audit events as JSON and extracts `level`, `verb` and `user` into Loki labels.
4. **loki.write** ships the parsed events to Loki with `job=kubernetes-audit` and `source=audit` labels.

Only the control-plane node writes the file, so each event reaches Loki once. The API server's [audit policy](../architecture/monitoring.md#audit-policy) decides what the file contains.

## Cluster Integration

Alloy needs Loki to accept writes. If Alloy starts first, it retries until Loki is ready. Logs it collects are queryable in Grafana Explore through the Loki data source.

The custom RBAC grants pod and namespace discovery and `get` on `pods/log`. It leaves out the chart's default Secret access and node proxy and metrics access. A ServiceMonitor scrapes Alloy's own metrics. Alloy keeps its log positions in `/var/lib/alloy` on each node, so a restarted collector resumes where it stopped. A rebuilt node starts with no positions and replays the logs of the pods on it. The pipeline is not a durable audit archive.

## Upstream Documentation

<https://grafana.com/docs/alloy>
