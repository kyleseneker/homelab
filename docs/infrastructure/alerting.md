# Alerting

Alertmanager routes alerts from Prometheus to a Slack `#alerts` channel. The kube-prometheus-stack ships ~100 default Kubernetes alerting rules, and custom homelab-specific rules supplement them for app health, backup health, and node-level monitoring.

## Architecture

```
Prometheus ──► Alertmanager ──► Slack #alerts
   ▲
   │
   ├── Default kube-prometheus rules (~100)
   ├── Custom homelab rules (homelab-rules.yml)
   └── Velero metrics (ServiceMonitor)

Loki ruler ──► Alertmanager
   ▲
   └── LogQL rules (ConfigMaps labelled loki_rule in monitoring)
```

## Slack Integration

Alertmanager sends notifications to a single `#alerts` channel via an Incoming Webhook.

### Setup

1. Create a Slack App at <https://api.slack.com/apps>
2. Enable **Incoming Webhooks** and add one to your `#alerts` channel
3. Write the webhook URL to Vault:

```bash
vault kv put homelab/infrastructure/alertmanager-slack \
  url=https://hooks.slack.com/services/T.../B.../xxx
```

The ExternalSecret syncs `alertmanager-slack-webhook` from Vault into the `monitoring` namespace. Alertmanager mounts it via `alertmanagerSpec.secrets` and reads the URL from `/etc/alertmanager/secrets/alertmanager-slack-webhook/url`.

### Routing

| Behavior | Value |
|----------|-------|
| Group by | `alertname`, `namespace` |
| Group wait | 30s |
| Group interval | 5m |
| Repeat interval | 4h |
| Inhibition | Critical suppresses warning for same alert+namespace |

The `Watchdog` alert is sent every minute to the heartbeat URL from Vault, a healthchecks.io check with a 5-minute period and 10-minute grace that emails when pings stop. To test it, silence `Watchdog` in Alertmanager for longer than both together, confirm `alertmanager_notifications_total{integration="webhook"}` stops rising and the down email arrives, then expire the silence and wait for the up email. `InfoInhibitor` goes to the null receiver.

## Custom Homelab Rules

Defined in `kube-prometheus-stack/homelab-rules.yml` as a standalone `PrometheusRule` resource. Prometheus discovers it because `ruleSelectorNilUsesHelmValues` is set to `false`.

### App Health

| Alert | Severity | For | Condition |
|-------|----------|-----|-----------|
| `MediaAppDown` | critical | 5m | Any media deployment has 0 available replicas |
| `GluetunVPNDown` | warning | 10m | Gluetun VPN sidecar container not ready |

### Infrastructure Health

| Alert | Severity | For | Condition |
|-------|----------|-----|-----------|
| `AuthentikDown` | critical | 5m | Authentik server deployment has 0 replicas |
| `LokiDown` | critical | 5m | Loki scrape target is unreachable |
| `AlloyLogsDropped` | warning | 15m | An Alloy collector keeps dropping log entries Loki failed to accept, labelled with the reason. Short drops under about five minutes don't fire |
| `LokiChunkFlushFailures` | warning | 30m | Loki keeps failing to flush chunks to Garage, including when the `loki` bucket is full. A NAS reboot's pause doesn't fire |
| `LokiCompactorStalled` | warning | 30m | Loki has not completed a compaction or retention run in two hours |
| `GarageDown` | critical | 5m | Garage has no available replica, so Velero's local backups and Loki's chunk flushes fail |
| `NFSStorageLow` | warning | 15m | Any PVC usage above 85% |
| `CertificateExpiringSoon` | warning | 1h | cert-manager certificate expires within 14 days |
| `CertificateNotReady` | warning | 15m | Certificate Ready condition is false, including failed initial issuance |
| `CiliumGatewaySecretMissing` | critical | 5m | No synced Gateway TLS secret in `cilium-secrets` |
| `KubeAPIServerNotReady` | critical | 5m | The API server is running but fails `/readyz`, for example when the KMS plugin cannot reach AWS KMS |
| `KubeAPIServerSecretEncryptionErrors` | warning | 5m | Secret encryption or decryption errors in the API server ([ADR-036](../decisions/036-etcd-secret-encryption.md)) |
| `KubeAPIServerAuditErrors` | warning | 5m | The API server failed to write audit events, so they were lost |

### Backup Health

| Alert | Severity | For | Condition |
|-------|----------|-----|-----------|
| `VeleroBackupFailed` | critical | -- | A Velero backup failed in the last 24h |
| `VeleroBackupPartialFailure` | warning | -- | A Velero backup partially failed in the last 24h |
| `VeleroBackupMissing` | warning | 1h | `velero-daily-stateful` has no successful backup in 25h |
| `VeleroWeeklyBackupMissing` | warning | 1h | `velero-weekly-full-cluster` has no successful backup in 8 days |
| `VeleroOffsiteBackupMissing` | critical | 1h | `velero-weekly-offsite` has no successful backup in 8 days |
| `VeleroOffsiteBSLUnavailable` | critical | 15m | The `offsite` backup location is unavailable |
| `VeleroLocalBSLUnavailable` | warning | 15m | The `local` Garage backup location is unavailable |
| `VeleroMetricsAbsent` | critical | 15m | Prometheus scrapes no Velero target |
| `EtcdBackupFailed` | critical | 5m | An `etcd-backup` Job failed, including its offsite upload |
| `EtcdBackupStale` | warning | 5m | `etcd-backup` has no successful run in 36h |
| `MediaConfigBackupFailed` | warning | 5m | A `config-backup-*` Job failed |
| `MediaConfigBackupStale` | warning | 15m | A `config-backup-*` CronJob has no successful run in 36h |
| `AuthentikBackupStale` | warning | 30m | `authentik-backup` has no successful run in 30h |
| `UptimeKumaBackupStale` | warning | 15m | `uptime-kuma-backup` has no successful run in 36h |
| `VaultSnapshotStale` | warning | 30m | `vault-snapshot` has no verified upload in 30h |
| `HomeAssistantBackupFailing` | warning | 1h | Home Assistant's last automatic backup succeeded over 36h ago, its last attempt failed or its next scheduled backup is overdue |
| `MediaConfigBackupVolumeUnmounted`, `UptimeKumaBackupVolumeUnmounted`, `HomeAssistantBackupVolumeUnmounted` | warning | 30m | The holder Deployment that keeps a dump volume mounted for Velero has no available replica |
| `AuthentikBackupVolumeUnmounted` | warning | 15m | The same, for `authentik-backup-holder` |

Requires Velero metrics to be enabled (`metrics.serviceMonitor.enabled: true` in the Velero Helm values).

To drill the failure alerts end to end, create a Job from the backup CronJob under a name its rule matches, such as `config-backup-drill` or `etcd-backup-drill`, with the data volumes removed and the command replaced by `exit 1`. The alert fires five minutes after the Job fails and resolves once the Job is deleted. The other alerts wait on time passing, so post them to Alertmanager's `/api/v2/alerts` with their rule's labels and annotations and an `endsAt` a few minutes out. Check delivery on Alertmanager's `alertmanager_notifications_total{integration="slack"}` and `alertmanager_notifications_failed_total` counters. Every alert should send one firing and one resolved notification.

### Restore Tests

Rules in `backups/restore-test` read the [restore test](restore-test.md)'s results from the Pushgateway and kube-state-metrics.

| Alert | Severity | For | Condition |
|-------|----------|-----|-----------|
| `RestoreTestFailed` | warning | 5m | A target's latest run did not pass |
| `RestoreTestStale` | warning | 10m | A target has not passed from the local backup in 54 hours, from the AWS copy in 15 days, or, for Vault's monthly test, in 62 days |
| `RestoreTestMissing` | warning | 30h local, 8d offsite, 32d Vault | No result exists for an expected target and source |
| `RestoreTestRowsDropped` | warning | 10m | A restored table, or a database's total outside tables its app prunes, has 20% fewer rows than its eight-day maximum |
| `RestoreTestExpectedFailureResolved` | info | 10m | A tier in the expected-failure register now passes; remove its entry |
| `RestoreSandboxLingering` | warning | -- | `restore-sandbox` has existed for six hours |
| `RestoreTestVolumesOrphaned` | warning | 1h | `nfs-restore-test` volumes exist without a sandbox |

### Recovery Drills

Rules in `homelab-recovery-drills` read the results each [recovery drill](../runbooks/recovery-drills.md) pushes to the Pushgateway.

| Alert | Severity | For | Condition |
|-------|----------|-----|-----------|
| `RecoveryDrillStale` | warning | 1h | A drill kind has not passed in 100 days |
| `RecoveryDrillMissing` | warning | 1h | No result exists for a drill kind that has passed before |

### Node Health

| Alert | Severity | For | Condition |
|-------|----------|-----|-----------|
| `HighNodeCPU` | warning | 15m | Sustained CPU above 85% |
| `HighNodeMemory` | warning | 15m | Memory usage above 90% |
| `NodeRootDiskFillingUp` | warning | 30m | Root filesystem above 80% full |
| `NodeDiskPressure` | critical | 5m | Root filesystem above 90% full |

These supplement the default kube-prometheus-stack node alerts, which use predictive thresholds rather than static ones. They select no job, so they also cover the Proxmox host (`instance="homelabpve01"`); the default alerts cover only the Kubernetes nodes.

### Proxmox Host Health

Metrics come from node-exporter on the hypervisor ([Proxmox Host Metrics](proxmox-host-metrics.md)).

| Alert | Severity | For | Condition |
|-------|----------|-----|-----------|
| `ProxmoxHostMetricsAbsent` | warning | 15m | The `proxmox-host` target is down or missing |
| `ProxmoxNVMeHealthStale` | warning | 15m | `nvme.prom` is over an hour old, or missing while the host is up |
| `ProxmoxNVMeCriticalWarning` | critical | 5m | The NVMe critical warning field is non-zero |
| `ProxmoxNVMeMediaErrors` | warning | 5m | The NVMe has logged any media and data integrity errors |
| `ProxmoxNVMeWearing` | warning | 1h | More than 80% of rated write endurance used |
| `ProxmoxCPUHot` | warning | 30m | CPU package at or above 95°C |

### Patching

Thresholds follow [ADR-032](../decisions/032-os-patching.md). Host data comes from the `apt` and patch window textfiles on the hypervisor. Node data comes from the `apt.prom` textfile that `node_apt_metrics` writes on each node, read by the cluster's node-exporter, and from [kured](kured.md).

| Alert | Severity | For | Condition |
|-------|----------|-----|-----------|
| `ProxmoxSecurityUpdatesPending` | warning | 3d | Debian security updates are pending on the host |
| `ProxmoxPackageListsStale` | warning | 1h | `apt-get update` has not succeeded for 2 days, or `apt.prom` is over an hour old or missing |
| `ProxmoxPatchWindowMissed` | warning | 1h | `pve-patch-window` has not succeeded for 35 days, or its timestamp is missing |
| `NodeRebootPending` | warning | 3d | A node has needed a reboot that kured has not done |
| `NodeSecurityUpdatesPending` | warning | 3d | Ubuntu security updates are pending on a node |
| `NodeUpdatesPending` | warning | 35d | Ubuntu updates are pending on a node; Kubernetes and Docker repository packages are excluded |
| `NodeUpdateDataStale` | warning | 1h | A node's package lists are 2 days old, or its `apt.prom` is over an hour old or missing |

### NAS Health

Defined in `snmp-exporter/prometheusrule.yml` from the UNAS Pro's SNMP agent ([SNMP Exporter](snmp-exporter.md)). The agent does not report drive or pool health.

| Alert | Severity | For | Condition |
|-------|----------|-----|-----------|
| `NASMetricsAbsent` | warning | 15m | The `unas-snmp` target is down or missing |
| `NASFanStopped` | critical | 5m | `fan1` or `fan2` reports 0 RPM |
| `NASHot` | warning | 15m | Any NAS temperature sensor at or above 80°C |

The root filesystem holds container images, the journal and `local-path` volumes. `make k8s-node-disk` caps the journal at 1G and sets the kubelet to remove images unused for 7 days, and any unused image once the disk passes 75%, so images alone do not reach the 80% alert. kubeadm's default starts that cleanup only at 85%. The kubelet settings are `k8s_kubelet_config` in `ansible/group_vars/all/vars.yml`, used by `kubeadm init` and merged into the cluster's `kubelet-config` ConfigMap, which joins and upgrades copy to each node.

### UniFi

Defined in `unpoller/prometheusrule.yml` from the UniFi controller's metrics ([unpoller](unpoller.md)). The internet alerts use the gateway's own checks, so a gateway reboot of two or three minutes stays inside their windows.

| Alert | Severity | For | Condition |
|-------|----------|-----|-----------|
| `UnpollerAbsent` | warning | 10m | The `unpoller` target is down or missing: the pod, the API key or the pinned certificate |
| `InternetDown` | critical | 5m | No gateway internet check succeeds on any WAN; Slack delivers it once the link is back |
| `InternetDegraded` | warning | 10m | The gateway's best internet check target answers less than 90% of the time |
| `UniFiDeviceRestarted` | warning | -- | A UniFi device has been up for less than 15 minutes |
| `UniFiDevicesDisconnected` | warning | 5m | The controller reports a disconnected device in the LAN, WAN or WLAN subsystem |

`unpoller/loki-rules.yml` alerts on the controller's own events in Loki. Each fires within a few minutes of the event and resolves ten minutes later. Client roams and connections, admin activity, updates and firewall blocks stay in Loki without alerting.

| Alert | Severity | Condition |
|-------|----------|-----------|
| `UniFiSecurityDetection` | warning | Any security event other than a firewall block, such as an intrusion detection hit, labelled with the event and source client |
| `UniFiDeviceEvent` | warning | A UniFi device event of medium severity or higher, such as a lost mesh link, a rogue AP or a device going offline, labelled with the device. Re-mesh recoveries and channel changes are excluded. A controller update can log one rogue AP for the gateway's own BSSID |
| `UniFiUnclassifiedEvent` | warning | An event in a category the other rules do not cover yet, such as a new WAN or power event; classify it into an alert or an exclusion |

## Adding New Rules

Add new `PrometheusRule` resources in the `monitoring` namespace. With `ruleSelectorNilUsesHelmValues: false`, Prometheus picks up all rules regardless of labels.

Example rule:

```yaml
apiVersion: monitoring.coreos.com/v1
kind: PrometheusRule
metadata:
  name: my-custom-rules
  namespace: monitoring
spec:
  groups:
    - name: my-group
      rules:
        - alert: MyAlert
          expr: some_metric > threshold
          for: 5m
          labels:
            severity: warning
          annotations:
            summary: "Short description"
            description: "Detailed description with {{ $labels.instance }}."
```

## Log Alerts

The Loki ruler evaluates LogQL rules and sends their alerts to the same Alertmanager, so routing and silences apply unchanged. Add a ConfigMap in `monitoring` labelled `loki_rule: "true"` whose data keys are rule files in the Prometheus format with LogQL expressions. Set a `namespace` label on each rule, since log alerts carry only the labels the expression keeps.

| File | Alerts |
|------|--------|
| `infrastructure/loki/home-assistant-rules.yml` | `HomeAssistantLoginFailures`, `HomeAssistantIPBanned` ([Home Assistant](../apps/home-assistant.md#monitoring)) |
| `infrastructure/unpoller/loki-rules.yml` | `UniFiSecurityDetection`, `UniFiDeviceEvent`, `UniFiUnclassifiedEvent` ([UniFi](#unifi)) |

## Silencing Alerts

To temporarily silence an alert, use the Alertmanager UI at `alertmanager.home.seneker.io`:

1. Navigate to **Silences** > **New Silence**
2. Add a matcher (e.g., `alertname = HighNodeCPU`)
3. Set duration and comment

Silences are ephemeral and not stored in Git.
