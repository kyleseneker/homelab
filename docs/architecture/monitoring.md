# Monitoring & Observability

This document covers the full monitoring and observability stack, including metrics collection, log aggregation, visualization, and alerting.

## Observability Stack Overview

The monitoring stack provides two parallel data pipelines -- one for metrics and one for logs -- converging in Grafana for unified visualization.

```mermaid
flowchart LR
    subgraph metricsPath["Metrics Pipeline"]
        nodeExp["Node Exporter"] --> prometheus["Prometheus"]
        ksm["kube-state-metrics"] --> prometheus
        kubelet["Kubelet /metrics"] --> prometheus
    end

    subgraph logsPath["Logs Pipeline"]
        pods["Application Pods"] --> alloy["Alloy\n(DaemonSet)"]
        auditLog["API Server\nAudit Log"] --> alloy
        alloy --> loki["Loki\n(single-binary)"]
    end

    subgraph visualization["Visualization & Alerting"]
        prometheus --> grafana["Grafana"]
        loki --> grafana
        prometheus --> alertmanager["Alertmanager"]
    end
```

## Component Inventory

| Component | Purpose | Deployment | Storage |
|-----------|---------|-----------|---------|
| Prometheus | Metrics collection, storage, and rule evaluation | StatefulSet | 20Gi PVC (`local-path`), 30d/18GB block retention |
| Grafana | Dashboards and visualization for metrics and logs | Deployment | 2Gi PVC (`nfs-client`) |
| Alertmanager | Alert routing, grouping, and notification | StatefulSet | Ephemeral |
| Node Exporter | Host-level hardware and OS metrics | DaemonSet | None |
| kube-state-metrics | Kubernetes object state metrics | Deployment | None |
| Loki | Log aggregation and querying | StatefulSet (single-binary) | Chunks in Garage, 10Gi `local-path` write-ahead log, 168h retention |
| Alloy | Pod log collection and shipping | DaemonSet | None (streams to Loki) |
| Exportarr | Prometheus metrics exporter for *arr apps | Multi-Deployment (one per target) | None |
| NUT Exporter | UPS metrics from the CyberPower unit via NUT | Deployment | None |
| Blackbox exporter | Git-managed HTTP/TLS endpoint probes | Deployment | None |
| unpoller | UniFi Wi-Fi, switch and gateway metrics and controller events | Deployment | None |
| Uptime Kuma | Synthetic HTTP/TCP/DNS monitoring | Deployment | 1Gi PVC (`local-path`) |
| VPA Recommender | Per-workload CPU/memory right-sizing recommendations | Deployment | None |
| Goldilocks | Auto-creates VPA CRs, provides recommendation dashboard | Deployment (controller + dashboard) | None |

## Metrics Pipeline

### Prometheus

Prometheus is deployed via the `kube-prometheus-stack` Helm chart and serves as the central metrics store.

| Setting | Value |
|---------|-------|
| Retention | 30 days or 18GB of persisted blocks, whichever is reached first |
| Storage | 20Gi PVC (`local-path`) |
| Access | `prometheus.home.seneker.io` |

Prometheus scrapes metrics from:

- **Node Exporter** -- CPU, memory, disk, network, and other host-level metrics from every node
- **kube-state-metrics** -- Kubernetes object states (pod status, deployment replicas, node conditions)
- **Kubelet metrics** -- Container resource usage and pod lifecycle events
- **Exportarr** -- *arr application metrics (queue depth, library size, missing episodes) via ServiceMonitors
- **NUT Exporter** -- UPS load, battery charge, runtime, and input voltage
- **unpoller** -- UniFi radio, extender, Wi-Fi client, switch port and gateway metrics from the controller API
- **Velero** -- backup and schedule status via its own ServiceMonitor
- **Application metrics** -- Targets declared by ServiceMonitor or PodMonitor resources; scrape annotations alone are not a configured discovery mechanism

!!! warning "Prometheus storage is node-pinned and unbacked"
    The TSDB lives on a `local-path` volume, so it is tied to whichever node first bound it, has no filesystem quota, and is excluded from Velero (Kopia cannot read `hostPath`). Losing that node loses all metrics history. This is a deliberate trade against the query performance and corruption risk of running a TSDB over NFS. Size retention limits persisted blocks to 18GB; the WAL and in-memory head persisted on disk still need additional space, so node disk alerts remain necessary.

### Endpoint Probes

Blackbox `Probe` resources verify trusted HTTPS against direct health endpoints and the expected Authentik login redirect for protected routes. The exporter verifies the Let's Encrypt certificate against its image's system root store. A redirect proves DNS/TLS/gateway/outpost reachability, not backend health; keep application and workload metrics alongside it. Probe failure, exporter scrape failure and absent group metrics have separate alerts.

### Network Monitoring

[unpoller](../infrastructure/unpoller.md) feeds the network into the same stack ([ADR-033](../decisions/033-network-monitoring.md)). Every 30 seconds it reads the UniFi controller: channel use, extender links, every Wi-Fi device's signal and experience score, switch ports, and the gateway's own internet checks and speed tests. It also forwards the controller's events to Loki as `job="unpoller"`.

The **Network** Grafana dashboard shows internet availability and latency, Wi-Fi conditions, the controller's events and device uptime on one page, so a problem can be matched to what the router recorded at the same moment. Internet latency is the gateway's average, refreshed every minute or two.

### Alertmanager

Alertmanager receives alerts from Prometheus and handles deduplication, grouping, silencing, and routing.

| Setting | Value |
|---------|-------|
| Access | `alertmanager.home.seneker.io` |
| Deployment | Part of kube-prometheus-stack |

### Node Exporter

Node Exporter runs as a DaemonSet, ensuring one instance per node. It exposes host-level metrics including:

- CPU utilization and load averages
- Memory and swap usage
- Disk I/O and filesystem capacity
- Network interface statistics
- System temperature (where available)

### kube-state-metrics

kube-state-metrics generates metrics about Kubernetes object states by listening to the Kubernetes API server. Key metrics include:

- Pod phase and container status
- Deployment and StatefulSet replica counts
- PersistentVolume and PVC status
- Node conditions and resource capacity

## Logs Pipeline

### Loki

Loki runs in **single-binary mode**, combining all Loki components (distributor, ingester, querier, compactor) in a single process. This simplifies deployment for a homelab-scale cluster.

| Setting | Value |
|---------|-------|
| Mode | Single-binary (monolithic) |
| Retention | 168 hours (7 days) |
| Storage | Chunks and index in Garage's `loki` bucket; write-ahead log on a 10Gi `local-path` claim |
| Access | Via Grafana data source |
| Alerting | Ruler sends LogQL alerts to Alertmanager |

!!! info "Object Storage"
    Loki keeps its chunks and index in Garage, the cluster's S3-compatible store, and only its write-ahead log and working files on local disk ([ADR-038](../decisions/038-loki-object-storage.md)). Incoming logs never wait on the NAS. A NAS pause delays flushes to Garage, and Loki retries them.

### Alloy

Alloy is Grafana's OpenTelemetry-compatible collector, deployed as a **DaemonSet** to collect logs from every node. It replaced Promtail as the recommended log collector.

| Setting | Value |
|---------|-------|
| Deployment | DaemonSet |
| Source | Pod logs via Kubernetes discovery |
| Destination | Loki |

#### Alloy Pipeline Configuration

Alloy uses a pipeline-based configuration that discovers, filters, relabels, and ships logs:

```mermaid
flowchart LR
    discovery["Kubernetes\nPod Discovery"] --> relabel["Relabel\n(namespace, pod,\ncontainer, node)"]
    relabel --> logScrape["Log Scrape\n(pod stdout/stderr)"]
    logScrape --> lokiWrite["Loki Write\nEndpoint"]

    auditFile["/var/log/kubernetes/\naudit/audit.log"] --> auditProcess["JSON Parse\n(level, verb, user)"]
    auditProcess --> lokiWrite
```

1. **Discovery:** Alloy uses the Kubernetes discovery mechanism to find all running pods on the node
2. **Relabeling:** Extracts and attaches metadata labels:
    - `namespace` -- Kubernetes namespace
    - `pod` -- Pod name
    - `container` -- Container name
    - `node` -- Node the pod is running on
3. **Log scrape:** Reads `stdout`/`stderr` log streams from discovered pods
4. **Audit log collection:** Tails the kube-apiserver audit log from the host filesystem and parses JSON fields into labels (see [Kubernetes Audit Logging](#kubernetes-audit-logging))
5. **Loki write:** Ships labeled log entries to Loki's push API

## Kubernetes Audit Logging

The Kubernetes API server is configured to write structured audit events to a log file on the control plane node. Alloy tails this file and ships the events to Loki.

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

Audit logs are rotated by the API server:

- **Max age:** 7 days
- **Max backups:** 3 files
- **Max size:** 100 MB per file

### Querying Audit Logs

In Grafana Explore, query Loki with:

- `{job="kubernetes-audit"}` -- all audit events
- `{job="kubernetes-audit", verb="delete"}` -- all delete operations
- `{job="kubernetes-audit", user="system:serviceaccount:argocd:argocd-server"}` -- events from a specific service account
- `{job="kubernetes-audit", level="Metadata"} | json | objectRef_resource="secrets"` -- secret access metadata without credential bodies

## Grafana

Grafana provides a unified interface for exploring both metrics (Prometheus) and logs (Loki).

| Setting | Value |
|---------|-------|
| Access | `grafana.home.seneker.io` |
| Storage | 2Gi PVC (`nfs-client`) |
| Admin Credentials | ExternalSecret (`grafana-admin`, synced from Vault) |

### Pre-Configured Data Sources

| Data Source | Type | Purpose |
|------------|------|---------|
| Prometheus | Metrics | Default metrics data source for dashboards |
| Loki | Logs | Log exploration and correlation with metrics |

Grafana is deployed with both data sources pre-configured via Helm values, eliminating manual setup after deployment.

!!! tip "Log Correlation"
    Use Grafana's split view to correlate metrics spikes with log entries. Select a time range on a Prometheus dashboard panel and switch to the Explore view with Loki to see logs from the same period.

## Capacity Planning

The cluster includes a capacity planning layer that surfaces resource right-sizing data and cluster-wide headroom visibility.

### VPA + Goldilocks

The Vertical Pod Autoscaler (VPA) recommender analyzes historical CPU and memory usage for each workload and computes right-sizing recommendations. Goldilocks automatically creates a VPA CR for every Deployment and StatefulSet in the cluster, eliminating manual VPA object management.

- **VPA Recommender**: Runs in `kube-system`, computes target/lower-bound/upper-bound recommendations, writes recommendations to VPA status; custom recommendation metrics are not configured in this repository
- **Goldilocks Controller**: Watches all namespaces (except `kube-node-lease`, `kube-public`) and creates `VerticalPodAutoscaler` CRs with `updateMode: "Off"`
- **Goldilocks Dashboard**: Web UI for browsing per-workload recommendations at `goldilocks.home.seneker.io`, protected by the Authentik outpost

VPA runs in recommend-only mode -- no pods are ever mutated. Recommendations are advisory and applied through manual manifest updates.

### Capacity Dashboards

Two custom Grafana dashboards (provisioned via sidecar ConfigMaps) complement the Goldilocks per-workload view with cluster-wide capacity data:

| Dashboard | Purpose |
|-----------|---------|
| Cluster Capacity Overview | CPU/memory requested vs allocatable vs used (timeseries + gauges), pod count, namespace breakdown pie charts |
| Namespace Resource Breakdown | Per-namespace tables with requests, limits, usage, and efficiency %, stacked usage timeseries |

These dashboards answer "how much headroom does the cluster have?" while Goldilocks answers "what should each workload request?"

## Data Flow Summary

```mermaid
flowchart TD
    subgraph nodes["Cluster Nodes"]
        ne["Node Exporter"]
        alloyDs["Alloy DaemonSet"]
        appPods["Application Pods"]
        auditLog["API Server\nAudit Log"]
    end

    router["Dream Router\nUniFi controller"]

    subgraph monitoring["monitoring Namespace"]
        prom["Prometheus\n30d retention\n20Gi"]
        loki["Loki\n168h retention\nchunks in Garage"]
        grafana["Grafana"]
        am["Alertmanager"]
        ksm["kube-state-metrics"]
        unpoller["unpoller"]
    end

    ne -->|"host metrics"| prom
    ksm -->|"k8s object metrics"| prom
    appPods -->|"ServiceMonitor / PodMonitor"| prom
    appPods -->|"stdout/stderr"| alloyDs
    auditLog -->|"audit events"| alloyDs
    router -->|"controller API"| unpoller
    unpoller -->|"Wi-Fi and device metrics"| prom
    unpoller -->|"controller events"| loki
    alloyDs -->|"labeled logs"| loki
    prom -->|"metrics queries"| grafana
    loki -->|"log queries"| grafana
    prom -->|"alerting rules"| am

    subgraph media["media Namespace"]
        exportarr["Exportarr\n(ServiceMonitors)"]
        arrApps["Sonarr, Radarr,\nProwlarr, Bazarr"]
    end

    arrApps -->|"API"| exportarr
    exportarr -->|"arr metrics"| prom
```
