# ADR-011: Prometheus, Grafana, Loki, and Alloy for Observability

## Status

Accepted

## Context

The cluster needs metrics collection, log aggregation, dashboarding, and alerting to monitor infrastructure health and application behavior. The solution must work on a resource-constrained single-host homelab without external cloud dependencies.

## Decision

Use the kube-prometheus-stack Helm chart (Prometheus, Grafana, Alertmanager, Node Exporter, kube-state-metrics) for metrics and alerting, Loki in single-binary mode for log storage, and Alloy as a DaemonSet log collector that ships pod logs and API server audit logs to Loki. Grafana serves as the unified dashboard for both metrics and logs.

Prometheus runs two replicas, one per worker. Grafana reads them through Thanos Querier, which merges them into one view. No other Thanos component is used.

Loki's chart comes from the grafana-community repository ([ADR-027](027-loki-community-chart.md)).

## Alternatives Considered

- **VictoriaMetrics**: Drop-in Prometheus replacement with better compression and lower resource usage. Strong choice, but kube-prometheus-stack's bundled Grafana dashboards, alerting rules, and recording rules provide significant out-of-the-box value that would need to be recreated.
- **A single Prometheus replica**: Uses less memory and disk, but metric alerts stop whenever its node drains, and a second Alertmanager does not help because nothing evaluates the rules.
- **Two replicas without Thanos Querier**: Alerting is just as reliable, but Grafana reads one replica at a time and shows that replica's gaps.
- **Thanos with object storage**: Its store gateway and compactor keep metrics for years and across clusters. One cluster with 30 days of diagnostic history does not need them.
- **Promtail**: Grafana's original log shipper. Replaced by Alloy, which is Grafana's recommended successor with OpenTelemetry-compatible pipelines and the same Loki write capability.
- **Fluentd / Fluent Bit**: General-purpose log shippers. More flexible but require more configuration for Kubernetes metadata enrichment and Loki output formatting. Alloy's native Kubernetes service discovery handles this with less config.
- **Elastic Stack (EFK)**: Powerful search and analytics but extremely resource-hungry. Elasticsearch alone would consume more memory than the entire monitoring namespace budget.
- **Loki distributed mode**: Horizontally scalable with separate read/write/backend components. Single-binary mode is sufficient for the cluster's log volume and avoids the extra complexity.

## Rationale

- **kube-prometheus-stack**: Ships with curated Grafana dashboards, Prometheus recording rules, and alerting rules for Kubernetes internals. Provides production-grade monitoring out of the box without assembling individual components.
- **Prometheus pair with Thanos Querier**: The standard high-availability layout for Prometheus. Each replica scrapes and alerts on its own, Alertmanager drops duplicate alerts, and the Querier fills one replica's gaps from the other. The Querier is stateless and outside the alert path, so its failure affects only dashboards.
- **Loki single-binary**: Minimal resource footprint, with chunks in object storage and the write-ahead log on local disk ([ADR-038](038-loki-object-storage.md)). Suitable for the cluster's log volume with 168-hour (7-day) retention.
- **Alloy as log collector**: Grafana's recommended replacement for Promtail. Provides Kubernetes pod log discovery with automatic label enrichment (namespace, pod, container) and JSON parsing for structured audit logs.
- **Unified Grafana**: One UI for metrics (Prometheus datasource) and logs (Loki datasource). Grafana is pre-configured with both datasources and Authentik SSO (ADR-010).
- **Alertmanager → Slack**: Alert routing sends severity warning+ alerts to Slack with grouping by alertname and namespace. Critical alerts suppress corresponding warnings via inhibition rules.
- **Retention sizing**: Each Prometheus replica retains up to 30 days of metrics, with an 18GB block-size cap and a 25Gi claim. The size cap leaves room for the WAL and head block. Loki retains 7 days of logs in a Garage bucket with a 20 GiB quota.

## Consequences

- Prometheus and Alertmanager each run two replicas, one per worker, so draining a node or upgrading leaves one of each alerting. A drained node's replicas wait for it to return. Both workers share one host, so a host outage still stops alerting, and the external heartbeat reports it.
- Every target is scraped twice, once by each replica.
- Alertmanager's replicas gossip silences and the notification log and keep them on Proxmox disks. A restart of the whole host keeps silences, and alerting does not depend on the NAS.
- Each Prometheus replica stores its data on its own Proxmox disk ([ADR-040](040-proxmox-csi-volumes.md)). The diagnostic history is not backed up. A replica that loses its volume starts with an empty TSDB while the other keeps its history.
- Each claim is its own filesystem. Retention limits and the volume usage alerts manage its growth.
- Loki's chunks reach the NAS through Garage, and its write-ahead log is on a Proxmox disk (ADR-038).
- Single-binary Loki cannot be horizontally scaled. If log volume outgrows a single instance, it would move to a scalable mode against the same object store.
- Some kube-prometheus-stack default scrape targets are disabled (kubeProxy, kubeEtcd, kubeControllerManager, kubeScheduler) because kubeadm's control plane configuration does not expose their metrics endpoints by default.
- ServiceMonitor and PodMonitor resources are discovered cluster-wide (`nilUsesHelmValues: false`), meaning any namespace can expose metrics to Prometheus by creating a monitor resource.
