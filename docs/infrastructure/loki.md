# Loki

Loki aggregates logs and indexes only their labels. It runs as a single binary.

## Details

| Field | Value |
|-------|-------|
| Chart | `loki` |
| Repository | <https://grafana-community.github.io/helm-charts> |
| Version | 22.0.1 |
| Namespace | `monitoring` (CreateNamespace=true) |

## Key Configuration

- **Deployment mode**: `Monolithic` (the single binary) with 1 replica
- **Authentication**: Disabled (`auth_enabled: false`)
- **Replication factor**: 1
- **Schema**: v13 with TSDB store, the `s3` object store and a 24-hour index period
- **Retention**: 168 hours (7 days)
- **Object storage**: Chunks, the TSDB index and delete requests live in Garage's `loki` bucket at `garage.garage.svc.cluster.local:3900` (path-style, region `garage`), under a 20 GiB quota ([ADR-038](../decisions/038-loki-object-storage.md)). The bucket's own key comes from ExternalSecret `loki-s3-credentials` (Vault `infrastructure/garage`) and is expanded into the config at startup.
- **Local disk**: The 10Gi `local-path` claim `storage-loki-0` at `/var/loki` holds the write-ahead log, the TSDB head and index cache, and the compactor's scratch space. The claim pins Loki to one node. The ingester flushes its chunks to Garage on shutdown and replays them from the write-ahead log after a crash. A running Loki rides out a Garage outage. Loki cannot start without Garage, because the compactor exits during startup, so the pod restarts until Garage is back.
- **Network**: Beyond the namespace defaults, Loki may reach only Garage's S3 port.
- **Backups**: None. Velero skips the claim (`backup.velero.io/backup-volumes-excludes`) and does not back up Garage's buckets, and logs are kept only 7 days.
- **Caches**: `chunksCache` and `resultsCache` are disabled
- **Gateway**: Disabled
- **Backend/read/write replicas**: 0 (all handled by the single binary)
- **Resources**:
    - Requests: 100m CPU, 256Mi memory
    - Limits: 500m CPU, 512Mi memory (the chart derives `GOMEMLIMIT` from the memory limit)
- **Ruler**: Evaluates LogQL alerting rules every minute and sends to every Alertmanager replica, found through the `_http-web._tcp` SRV record of the `alertmanager-operated` Service. The rules sidecar copies ConfigMaps labelled `loki_rule` in `monitoring` into `/rules/fake`, the directory of the single tenant Loki uses without `auth_enabled`. Its Role covers this namespace only, and it reads ConfigMaps, never Secrets.
- **Memberlist**: The memberlist Service publishes not-ready addresses. The single replica is its own only peer, and Loki exits if its startup join fails 10 times. Without not-ready addresses, the join would wait until the Pod is ready.

## Cluster Integration

Loki receives log streams from [Alloy](alloy.md), which ships pod logs and the API server audit log from every node.

Grafana (part of kube-prometheus-stack) has Loki pre-configured as a data source at:

```
http://loki.monitoring.svc.cluster.local:3100
```

Users query logs through Grafana Explore using LogQL.

Nothing sequences Alloy and Loki. Alloy buffers and retries until Loki is ready.

Loki's metrics carry `app_instance="loki"` from the ServiceMonitor. `LokiChunkFlushFailures` is also how a full `loki` bucket shows up. The Loki and Alloy alerts are listed in [Alerting](alerting.md#infrastructure-health), and the log alert rules the ruler evaluates in [Log Alerts](alerting.md#log-alerts).

## Upgrades

The chart comes from the grafana-community repository ([ADR-027](../decisions/027-loki-community-chart.md)). Take chart majors one at a time and read each section of the chart README's [Upgrading](https://github.com/grafana-community/helm-charts/blob/main/charts/loki/README.md#upgrading) notes. Renovate opens one PR per major.

- The values schema rejects unknown top-level keys, so a leftover or misspelled key fails rendering.
- StatefulSet volume claim fields (storage class, size, access modes) and the selector are immutable. A change to them fails the Argo CD sync instead of applying.
- The Pod template carries no chart label, so a chart bump restarts Loki only when the Pod spec changes.
- The StatefulSet's claim retention policy is `Retain`, so deleting or scaling down the StatefulSet keeps `storage-loki-0`.

## Upstream Documentation

<https://grafana.com/oss/loki>
