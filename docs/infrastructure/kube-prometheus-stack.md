# kube-prometheus-stack

kube-prometheus-stack bundles Prometheus, Grafana, Alertmanager, Node Exporter, kube-state-metrics and the Prometheus Operator into one Helm release. Thanos Querier runs beside it from a plain manifest. How the monitoring pieces fit together is in [Monitoring & Observability](../architecture/monitoring.md).

## Details

| Field | Value |
|-------|-------|
| Chart | `kube-prometheus-stack` |
| Repository | <https://prometheus-community.github.io/helm-charts> |
| Version | 96.9.3 |
| Namespace | `monitoring` (CreateNamespace=true, ServerSideApply=true) |

## Key Configuration

### Prometheus

- **Replicas**: Two, one on each worker (`podAntiAffinity: hard`). Each scrapes every target, evaluates every rule and sends its alerts to Alertmanager, so alerts keep working while a node reboots. A drained node's replica waits for the node to return.
- **Retention**: 30 days or 18GB of persisted blocks, whichever comes first. The WAL and head need space beyond that.
- **Storage**: 25Gi `proxmox-lvm` PVC per replica, leaving room above the retention size for the WAL, the head and compaction
- **Resources**: Requests 200m CPU and 512Mi memory, limits 1 CPU and 2Gi memory
- **Route**: `prometheus.home.seneker.io`, behind the Authentik proxy outpost. The Service uses `ClientIP` session affinity, so the UI stays on one replica.
- **Service discovery**: `serviceMonitorSelectorNilUsesHelmValues` and `podMonitorSelectorNilUsesHelmValues` are `false`, so Prometheus picks up every ServiceMonitor and PodMonitor in every namespace. `Probe` and `ScrapeConfig` resources use the chart's default selector and need the `release: kube-prometheus-stack` label.
- **Rules**: `ruleSelectorNilUsesHelmValues: false`, so every `PrometheusRule` in the cluster is loaded. The homelab rules and the other apps' rules are listed in [Alerting](alerting.md).

### Thanos Querier

The replicas scrape separately, so each has a gap from its own node's reboots. Thanos Querier (`thanos-query.yml`) reads both and returns one merged result, and Grafana queries it instead of Prometheus.

- **Sidecar**: `prometheusSpec.thanos` adds a Thanos container to each Prometheus pod, and `thanosService` is the headless Service the Querier finds them through.
- **Deduplication**: `prometheus_replica` and `prometheus` are both replica labels, so results carry the same labels as a direct Prometheus query.
- **Scope**: No object storage, store gateway or compactor. The Querier keeps no data, and alerts do not pass through it.
- **Version**: The Querier's image is pinned in its manifest. The sidecar's comes from the chart.

### Grafana

- **Admin credentials**: ExternalSecret `grafana-admin`, from Vault `infrastructure/grafana` (`admin-user` and `admin-password`)
- **Sign-in**: Authentik OIDC, with the client secret from `grafana-oidc-secret`. Members of `authentik Admins` get the Admin role and everyone else Viewer ([Authentik](authentik.md#native-oidc-and-direct-routes)).
- **Storage**: 2Gi PVC on `nfs-client`
- **Route**: `grafana.home.seneker.io`
- **Security context**: Runs as UID/GID 472
- **Data sources**: Prometheus through Thanos Querier at `http://thanos-query.monitoring.svc.cluster.local:9090`, and Loki at `http://loki.monitoring.svc.cluster.local:3100`
- **Unified storage**: `grafana.ini` sets `unified_storage.migration_parquet_buffer`, so Grafana's migration into unified storage stages through Parquet and avoids SQLite lock contention on the NFS volume

### Alertmanager

- **Replicas**: Two, one on each worker (`podAntiAffinity: hard`). They gossip on port 9094, so they share silences and the notification log and send each notification once. Prometheus and the Loki ruler send every alert to both.
- **Storage**: 1Gi `proxmox-lvm` PVC per replica for silences and the notification log, so they survive restarts, including a restart of the whole host. Excluded from Velero.
- **Route**: `alertmanager.home.seneker.io`, behind the Authentik proxy outpost
- **Secrets**: `alertmanager-slack-webhook` and `alertmanager-heartbeat`, mounted through `alertmanagerSpec.secrets`
- **Routing and receivers**: Slack `#alerts`, the Watchdog heartbeat and the null receiver ([Alerting](alerting.md#slack-integration))

### Node Exporter

- Runs as a DaemonSet on every node and exposes host metrics (CPU, memory, disk, network).
- `extraArgs` adds the textfile directory that `node_apt_metrics` writes `apt.prom` into ([ADR-032](../decisions/032-os-patching.md)).
- The DaemonSet sees only the VMs. The Proxmox host runs its own node-exporter, scraped as the `proxmox-host` job ([Proxmox Host Metrics](proxmox-host-metrics.md)).

### kube-state-metrics

- Enabled. It exports the state of Kubernetes objects such as Deployments, pods and nodes.

### Custom Dashboards

Two capacity planning dashboards are provisioned through sidecar ConfigMaps labelled `grafana_dashboard: "1"`:

| Dashboard | Description |
|-----------|-------------|
| Cluster Capacity Overview | CPU/memory requested vs allocatable vs used, utilization gauges, pod count, namespace pie charts |
| Namespace Resource Breakdown | Per-namespace tables with requests, limits, usage, efficiency %, stacked usage timeseries |

[unpoller](unpoller.md) carries the Network dashboard and five vendored UniFi-Poller dashboards in its application directory. The chart's built-in dashboards cover the detailed drill-down views.

### Disabled Components

These scrapes are disabled. kube-proxy is absent because Cilium replaces it. etcd, the scheduler and the controller-manager need explicit secure scrape configuration, which is a monitoring gap:

- `kubeProxy`
- `kubeEtcd`
- `kubeControllerManager`
- `kubeScheduler`

## Cluster Integration

Applications expose metrics through `ServiceMonitor` or `PodMonitor` resources, which Prometheus discovers on its own. Grafana shows dashboards over Prometheus and Loki.

The API server reaches the operator's admission webhook on TCP 10250 through the `prometheus-operator` policy in the app's `networkpolicy.yml`. That lets rules be validated and mutated during both apply and Argo CD server-side diff. The rule includes Cilium's `remote-node` identity, because control-plane traffic can use the node's Cilium internal address.

The stack depends on `proxmox-lvm` for Prometheus and Alertmanager, NFS for Grafana and cert-manager for the Gateway certificate.

## Upgrades

Take chart majors one at a time and read each section of the upstream `UPGRADE.md`. Renovate opens one PR per major. Argo CD applies the CRDs from the chart with server-side apply, so the manual `kubectl apply` CRD steps in that guide are not needed.

- **Distroless images:** the Prometheus and Grafana images have no shell or `wget`, and Grafana's root filesystem is read-only. Query Prometheus through the API server instead of `kubectl exec`, as `scripts/check-alert-metrics.sh` does: `kubectl get --raw /api/v1/namespaces/monitoring/services/kube-prometheus-stack-prometheus:http-web/proxy/api/v1/query?query=up`.
- **node-exporter arguments:** the node-exporter subchart sets the filesystem excludes in `defaultArgs` and appends `extraArgs` after them. node-exporter refuses a repeated flag and crash-loops, so `extraArgs` carries only the textfile directory. Render the DaemonSet's args after any node-exporter major.
- Grafana's update checker and plugin installer log timeouts reaching grafana.com, because egress to the internet is blocked. They are harmless.

## Upstream Documentation

<https://github.com/prometheus-community/helm-charts>
