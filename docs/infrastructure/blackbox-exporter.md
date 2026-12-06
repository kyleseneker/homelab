# Blackbox Exporter

The Prometheus Blackbox Exporter probes the cluster's HTTPS endpoints from Git-managed `Probe` resources, so the monitor inventory is reproducible ([ADR-022](../decisions/022-synthetic-monitoring-and-delivery.md)).

## Details

| Field | Value |
|-------|-------|
| Chart | `prometheus-blackbox-exporter` |
| Repository | <https://prometheus-community.github.io/helm-charts> |
| Version | 12.0.0 |
| Namespace | `monitoring` |
| Port | 9115 |

## Key Configuration

| Probe | Module | Passes when | Targets |
|-------|--------|-------------|---------|
| `sso-protected` | `http_auth_redirect` | A 302 whose `Location` points at the Authentik outpost or authorize endpoint | The routes behind the Authentik proxy outpost |
| `direct` | `http_2xx` | A 200 | Argo CD, Homepage, Grafana, Jellyfin and Home Assistant |

Both probes run every 60 seconds, follow no redirects and use IPv4. The exporter verifies the Let's Encrypt certificate against its image's system root store. Each `Probe` carries the `release: kube-prometheus-stack` label that Prometheus's probe selector needs. The targets are listed in `probes.yml`.

## Cluster Integration

A login redirect shows that DNS, TLS, the Cilium Gateway and the outpost answer. It does not show that the protected backend or media playback works, so keep workload metrics alongside these probes. The probes run inside the cluster and share its failure domain. The external Watchdog heartbeat covers a total monitoring failure ([Alerting](alerting.md#endpoint-probes)).

When testing the alerts, treat endpoint failure, a bad certificate, a stopped exporter and missing metrics as separate cases.

Source: `k8s/clusters/homelabk8s01/infrastructure/blackbox-exporter/`.

## Upstream Documentation

<https://github.com/prometheus/blackbox_exporter>
