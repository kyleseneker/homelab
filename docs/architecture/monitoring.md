# Monitoring & Observability

How metrics, logs and alerts fit together ([ADR-011](../decisions/011-observability-stack.md)). Each component's page holds its configuration.

## Data Flow

```mermaid
flowchart TD
    subgraph nodes["Cluster Nodes"]
        ne["Node Exporter"]
        alloyDs["Alloy DaemonSet"]
        appPods["Application Pods"]
        auditLog["API Server\nAudit Log"]
    end

    subgraph outside["Outside the Cluster"]
        host["Proxmox host\nnode-exporter, NUT"]
        nas["UNAS Pro\nSNMPv3"]
        router["Dream Router\nUniFi controller"]
        heartbeat["External\nheartbeat"]
    end

    subgraph monitoring["monitoring Namespace"]
        prom["Prometheus\n(two replicas)"]
        thanos["Thanos Querier"]
        loki["Loki"]
        grafana["Grafana"]
        am["Alertmanager"]
        ksm["kube-state-metrics"]
        exporters["NUT, SNMP and\nBlackbox exporters"]
        unpoller["unpoller"]
        pgw["Pushgateway"]
    end

    garage["Garage\nloki bucket"]
    slack["Slack #alerts"]

    ne -->|"host metrics"| prom
    ksm -->|"k8s object metrics"| prom
    appPods -->|"ServiceMonitor / PodMonitor"| prom
    host --> prom
    host --> exporters
    nas --> exporters
    exporters --> prom
    router -->|"controller API"| unpoller
    unpoller -->|"Wi-Fi and device metrics"| prom
    unpoller -->|"controller events"| loki
    pgw -->|"batch job results"| prom
    appPods -->|"stdout/stderr"| alloyDs
    auditLog -->|"audit events"| alloyDs
    alloyDs -->|"labeled logs"| loki
    loki --> garage
    prom --> thanos
    thanos -->|"metrics queries"| grafana
    loki -->|"log queries"| grafana
    prom -->|"alerting rules"| am
    loki -->|"LogQL rules"| am
    am --> slack
    am -->|"Watchdog"| heartbeat
```

| Component | Role |
|-----------|------|
| [kube-prometheus-stack](../infrastructure/kube-prometheus-stack.md) | Prometheus, Thanos Querier, Grafana, Alertmanager, Node Exporter and kube-state-metrics |
| [Loki](../infrastructure/loki.md) | Log storage and LogQL alerting |
| [Alloy](../infrastructure/alloy.md) | DaemonSet collecting pod logs and the API server audit log |
| [Proxmox host metrics](../infrastructure/proxmox-host-metrics.md) | node-exporter on the hypervisor, for hardware the VMs cannot see |
| [NUT Exporter](../infrastructure/nut-exporter.md) | UPS metrics from the NUT server on the Proxmox host |
| [SNMP Exporter](../infrastructure/snmp-exporter.md) | UNAS Pro metrics over SNMPv3 |
| [unpoller](../infrastructure/unpoller.md) | UniFi Wi-Fi, switch and gateway metrics and controller events |
| [Blackbox Exporter](../infrastructure/blackbox-exporter.md) | Git-managed HTTPS endpoint probes |
| [Pushgateway](../infrastructure/pushgateway.md) | Results pushed by the restore test and recovery drills |
| [Exportarr](../apps/exportarr.md) | Metrics from Sonarr, Radarr, Prowlarr and Bazarr |
| [Uptime Kuma](../apps/uptime-kuma.md) | Status page and synthetic checks |
| [Alerting](../infrastructure/alerting.md) | Alert rules and Slack routing |

## Metrics

Prometheus is the central metrics store. Besides Node Exporter, kube-state-metrics and the kubelets, it scrapes the exporters above and any target declared by a ServiceMonitor or PodMonitor; scrape annotations alone are not a discovery mechanism. Velero, Garage, Alloy and Loki expose their own ServiceMonitors.

Prometheus runs two replicas, one per worker, that scrape the same targets separately. Each has a gap from its own node's reboots, so Grafana reads them through [Thanos Querier](../infrastructure/kube-prometheus-stack.md#thanos-querier), which merges both into one view.

Each replica keeps its TSDB on its own `proxmox-lvm` volume, which is not backed up. [Storage](storage.md#infrastructure-storage) explains the trade-off.

Blackbox `Probe` resources check trusted HTTPS against direct health endpoints, and the expected Authentik login redirect for protected routes ([ADR-022](../decisions/022-synthetic-monitoring-and-delivery.md)). A redirect proves that DNS, TLS, the Gateway and the outpost work, not that the backend is healthy, so application and workload metrics stay alongside it.

unpoller brings the network into the same stack ([ADR-033](../decisions/033-network-monitoring.md)). The **Network** Grafana dashboard shows internet availability and latency, Wi-Fi conditions, the controller's events and device uptime on one page, so a problem can be matched to what the router recorded at the same moment.

## Logs

Loki runs as a single binary. It keeps chunks and index in Garage's `loki` bucket, and only its write-ahead log and working files on a `proxmox-lvm` volume ([ADR-038](../decisions/038-loki-object-storage.md)), so incoming logs never wait on the NAS. Logs are kept 7 days. Loki's ruler evaluates LogQL alert rules and sends them to Alertmanager.

Alloy runs on every node and ships two streams:

```mermaid
flowchart LR
    discovery["Kubernetes\nPod Discovery"] --> relabel["Relabel\n(namespace, pod,\ncontainer, node)"]
    relabel --> logScrape["Log Stream\n(Kubernetes API)"]
    logScrape --> lokiWrite["Loki Write\nEndpoint"]

    auditFile["/var/log/kubernetes/\naudit/audit.log"] --> auditProcess["JSON Parse\n(level, verb, user)"]
    auditProcess --> lokiWrite
```

Each instance streams the logs of pods on its own node through the Kubernetes API. The audit log exists only on the control-plane node. [Alloy](../infrastructure/alloy.md) describes both pipelines.

## Alerting

Prometheus rules and Loki's LogQL rules both go to Alertmanager, which routes to a Slack `#alerts` channel. Prometheus and Alertmanager each run two replicas, one per worker, so rebooting a node does not stop metric alerts. Both Prometheus replicas send every alert, and Alertmanager drops the duplicates. Loki runs one replica, so its log alerts pause while it moves. Alertmanager also sends a Watchdog heartbeat to an external service, which raises an alarm if the heartbeat stops. [Alerting](../infrastructure/alerting.md) lists the custom rules.

## Kubernetes Audit Logging

The API server writes structured audit events to a log file on the control-plane node. Alloy tails this file and ships the events to Loki.

### Audit Policy

The audit policy (`/etc/kubernetes/audit/audit-policy.yml`) starts from the upstream reference policy in Kubernetes' [`configure-helper.sh`](https://github.com/kubernetes/kubernetes/blob/master/cluster/gce/gci/configure-helper.sh) and covers the areas CIS Kubernetes Benchmark 3.2.2 lists. The first matching rule wins:

| Event Category | Audit Level | Examples |
|---------------|-------------|---------|
| Credential-bearing requests | Metadata | Every verb on Secrets, ConfigMaps, service-account tokens and TokenReviews, including list and watch; bodies are excluded |
| Remote access | Metadata | `pods/exec`, `pods/attach`, `pods/portforward`, `pods/proxy` and `services/proxy` |
| RBAC changes | RequestResponse | Changes to roles, clusterroles, and bindings |
| Certificate requests | RequestResponse | Creating, changing and approving certificate signing requests |
| Infrastructure mutations | RequestResponse | Namespace, node, and PV changes |
| Everything else | Metadata | Remaining reads, lists and changes |
| Not logged | None | Health and OpenAPI endpoints, watches, Events, lease renewals, endpoint leader election, and named controller bookkeeping |

Watches are skipped because informers reconnect every few minutes; the list that seeds each informer is still logged. The bookkeeping rules name the controller's service account, so the same request from anyone else is still logged. They cover the VPA recommender and Goldilocks updating VPA objects, Kyverno's cleanup controller checking its own permissions, and Kyverno's reports controller managing its reports. `omitManagedFields` keeps managed fields out of logged bodies.

The API server reads the policy only at startup. The `k8s_control_plane` role restarts the API server container when the policy changes, then waits for `/readyz`.

### Log Rotation

The API server rotates audit logs:

- **Max age:** 7 days
- **Max backups:** 3 files
- **Max size:** 100 MB per file

### Querying Audit Logs

In Grafana Explore, query Loki with:

- `{job="kubernetes-audit"}`: all audit events
- `{job="kubernetes-audit", verb="delete"}`: all delete operations
- `{job="kubernetes-audit", user="system:serviceaccount:argocd:argocd-server"}`: events from a specific service account
- `{job="kubernetes-audit", level="Metadata"} | json | objectRef_resource="secrets"`: secret access metadata without credential bodies

## Grafana

Grafana has Prometheus (through Thanos Querier) and Loki provisioned as data sources, so metrics and logs can be explored side by side. Its dashboards are the chart's built-in ones, two capacity dashboards ([kube-prometheus-stack](../infrastructure/kube-prometheus-stack.md#custom-dashboards)) and the network dashboards that ship with [unpoller](../infrastructure/unpoller.md#dashboards).

## Capacity Planning

The [VPA](../infrastructure/vpa.md) recommender computes CPU and memory recommendations for each workload, and [Goldilocks](../infrastructure/goldilocks.md) creates a recommend-only VPA object for every workload and shows the results on a dashboard ([ADR-015](../decisions/015-vpa-goldilocks-capacity-planning.md)). No pod is ever resized automatically. The capacity dashboards in Grafana show cluster-wide headroom, while Goldilocks shows what each workload should request.
