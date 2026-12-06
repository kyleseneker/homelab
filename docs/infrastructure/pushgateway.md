# Pushgateway

The Pushgateway holds results pushed by batch jobs until Prometheus scrapes them. Its clients are the [restore test](restore-test.md) and, through a port-forward from a workstation, each [recovery drill](../runbooks/recovery-drills.md). Prometheus documents this, the outcome of a service-level batch job, as the Pushgateway's intended use.

## Details

| Field | Value |
|-------|-------|
| Chart | `prometheus-pushgateway` |
| Repository | <https://prometheus-community.github.io/helm-charts> |
| Version | 3.11.2 |
| Namespace | `monitoring` |
| Service | `pushgateway-prometheus-pushgateway:9091` |
| Persistence | `/data/pushgateway.data` on a 64Mi `nfs-client` claim, so results survive a restart |
| Scraping | ServiceMonitor with `honorLabels: true`, so pushed `job`, `target`, `source` and `drill` labels are kept |
| Network | Ingress on 9091 from the restore test in `backups`; Prometheus scrapes it from inside `monitoring` |

## Cluster Integration

The Pushgateway never forgets a pushed series. A target removed from the restore test keeps its last values until its group is deleted:

```bash
kubectl -n monitoring port-forward svc/pushgateway-prometheus-pushgateway 9091
curl -X DELETE http://localhost:9091/metrics/job/restore_test/target/<target>/source/local
```

## Upstream Documentation

<https://github.com/prometheus/pushgateway>
