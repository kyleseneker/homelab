# Alerting

Alertmanager routes alerts from Prometheus and the Loki ruler to the Slack `#alerts` channel. kube-prometheus-stack ships the upstream Kubernetes alerting rules. This page lists the homelab rules that supplement them, wherever they are defined. Alertmanager's own configuration is in [kube-prometheus-stack](kube-prometheus-stack.md#alertmanager).

## Architecture

```
Prometheus ──► Alertmanager ──► Slack #alerts
   ▲                │
   │                └──► Watchdog heartbeat
   ├── Default kube-prometheus-stack rules
   ├── homelab-rules.yml
   └── Each app's PrometheusRule

Loki ruler ──► Alertmanager
   ▲
   └── LogQL rules (ConfigMaps labelled loki_rule in monitoring)
```

## Slack Integration

Alertmanager sends notifications to a single `#alerts` channel through an Incoming Webhook.

### Setup

1. Create a Slack App at <https://api.slack.com/apps>.
2. Enable **Incoming Webhooks** and add one to the `#alerts` channel.
3. Write the webhook URL to Vault:

```bash
SECRET_PATH=infrastructure/alertmanager-slack KEY=url make vault-put-secret
```

The ExternalSecret syncs `alertmanager-slack-webhook` from Vault into the `monitoring` namespace. Alertmanager mounts it through `alertmanagerSpec.secrets` and reads the URL from `/etc/alertmanager/secrets/alertmanager-slack-webhook/url`. The heartbeat URL comes the same way from `infrastructure/alertmanager-heartbeat`.

### Routing

| Behavior | Value |
|----------|-------|
| Group by | `alertname`, `namespace` |
| Group wait | 30s |
| Group interval | 5m |
| Repeat interval | 1h for critical, 4h for everything else |
| Inhibition | Critical suppresses warning for the same alert and namespace. `InfoInhibitor` suppresses info alerts in its namespace |

The `Watchdog` alert goes every minute to the heartbeat URL, a healthchecks.io check with a 5-minute period and 10-minute grace that emails when pings stop. To test it, silence `Watchdog` in Alertmanager for longer than both together, confirm `alertmanager_notifications_total{integration="webhook"}` stops rising and the down email arrives, then expire the silence and wait for the up email. `InfoInhibitor` goes to the null receiver.

## Custom Homelab Rules

Most are in `kube-prometheus-stack/homelab-rules.yml`. Others sit beside the app they watch, and each section names the file. Prometheus loads every `PrometheusRule` because `ruleSelectorNilUsesHelmValues` is `false`.

### App Health

| Alert | Severity | For | Condition |
|-------|----------|-----|-----------|
| `MediaAppDown` | critical | 5m | Any media deployment has 0 available replicas |
| `GluetunVPNDown` | warning | 10m | Gluetun VPN sidecar container not ready |
| `ExportarrMetricsAbsent` | warning | 15m | Prometheus scrapes no Exportarr target |
| `PodCrashLooping` | warning | 10m | A container restarted more than 5 times in an hour |
| `ContainerRestartingSlowly` | warning | 30m | A container restarted more than 5 times in 6 hours |
| `ContainerOOMKilled` | warning | 5m | A container's last termination was an OOM kill |
| `HomeAssistantMetricsUnavailable` | warning | 15m | Prometheus cannot scrape Home Assistant (`apps/home-assistant/prometheusrule.yml`) |

### Infrastructure Health

| Alert | Severity | For | Condition |
|-------|----------|-----|-----------|
| `AuthentikDown` | critical | 5m | Authentik server deployment has 0 available replicas |
| `AuthentikLdapOutpostDown` | warning | 5m | The `authentik-ldap` outpost has 0 available replicas, so new Jellyfin sign-ins fail |
| `MultusUnavailable` | critical | 5m | `kube-multus-ds` has unavailable or missing pods |
| `LokiDown` | critical | 5m | Loki scrape target is unreachable |
| `AlloyDown` | warning | 5m | Fewer Alloy collectors are available than scheduled, so some nodes have no pod log collection |
| `AlloyLogsDropped` | warning | 15m | An Alloy collector keeps dropping log entries Loki failed to accept, labelled with the reason. Short drops under about five minutes don't fire |
| `LokiChunkFlushFailures` | warning | 30m | Loki keeps failing to flush chunks to Garage, including when the `loki` bucket is full. A NAS reboot's pause doesn't fire (`loki/prometheusrule.yml`) |
| `LokiCompactorStalled` | warning | 30m | Loki has not completed a compaction or retention run in two hours (`loki/prometheusrule.yml`) |
| `GarageDown` | critical | 5m | Garage has no available replica, so Velero's local backups and Loki's chunk flushes fail |
| `NFSStorageLow` | warning | 15m | Any PVC usage above 85% |
| `MediaLibrarySpaceLow` | warning | 30m | The `media-data` library has less than 15% free |
| `MediaLibraryFillingUp` | warning | 1h | At the last 6 hours' rate, `media-data` fills within 14 days |
| `MediaLibraryMetricsAbsent` | warning | 1h | No volume statistics for `media-data` |
| `CertificateExpiringSoon` | warning | 1h | cert-manager certificate expires within 14 days |
| `CertificateNotReady` | warning | 15m | Certificate Ready condition is false, including failed initial issuance |
| `CertManagerMetricsAbsent` | warning | 15m | cert-manager's certificate metrics are missing |
| `CiliumGatewaySecretMissing` | critical | 5m | No synced Gateway TLS secret in `cilium-secrets` |
| `KubeAPIServerNotReady` | critical | 5m | The API server is running but fails `/readyz`, for example when the KMS plugin cannot reach AWS KMS |
| `KubeAPIServerSecretEncryptionErrors` | warning | 5m | Secret encryption or decryption errors in the API server ([ADR-036](../decisions/036-etcd-secret-encryption.md)) |
| `KubeAPIServerAuditErrors` | warning | 5m | The API server failed to write audit events, so they were lost |

### Endpoint Probes

Defined in `blackbox-exporter/prometheusrule.yml` from the [Blackbox Exporter](blackbox-exporter.md)'s probes.

| Alert | Severity | For | Condition |
|-------|----------|-----|-----------|
| `EndpointProbeFailing` | warning | 5m | A probe does not get its expected answer, which is a login redirect for proxied routes and a 200 for direct ones |
| `EndpointProbeSlow` | info | 10m | A probe takes more than 5 seconds |
| `EndpointProbeScrapeFailed` | warning | 5m | Prometheus cannot scrape a probe through the exporter |
| `EndpointProbeMetricsAbsent` | warning | 10m | The `sso-protected` or `direct` probe has no results |
| `EndpointCertificateExpiringSoon` | warning | 1h | A served certificate expires within 14 days, so cert-manager is not renewing it |

### UPS Health

Metrics come from the [NUT Exporter](nut-exporter.md).

| Alert | Severity | For | Condition |
|-------|----------|-----|-----------|
| `UPSOnBattery` | critical | 1m | The UPS is on battery |
| `UPSBatteryLow` | critical | 1m | Battery charge below 50% |
| `UPSHighLoad` | warning | 5m | UPS load above 80% |
| `NUTExporterDown` | warning | 5m | The exporter's scrape target is down |
| `UPSDataAbsent` | critical | 15m | No UPS battery metric exists, which covers the Proxmox host being down |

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
| `EtcdBackupFailed` | critical | 5m | An `etcd-backup` Job failed, including its offsite upload (`etcd-backup/prometheusrule.yml`) |
| `EtcdBackupStale` | warning | 5m | `etcd-backup` has no successful run in 36h |
| `MediaConfigBackupFailed` | warning | 5m | A `config-backup-*` Job failed |
| `MediaConfigBackupStale` | warning | 15m | A `config-backup-*` CronJob has no successful run in 36h |
| `AuthentikBackupStale` | warning | 30m | `authentik-backup` has no successful run in 30h |
| `UptimeKumaBackupStale` | warning | 15m | `uptime-kuma-backup` has no successful run in 36h |
| `VaultSnapshotStale` | warning | 30m | `vault-snapshot` has no verified upload in 30h |
| `HomeAssistantBackupFailing` | warning | 1h | Home Assistant's last automatic backup succeeded over 36h ago, its last attempt failed or its next scheduled backup is overdue |
| `MediaConfigBackupVolumeUnmounted`, `UptimeKumaBackupVolumeUnmounted`, `HomeAssistantBackupVolumeUnmounted` | warning | 30m | The holder Deployment that keeps a dump volume mounted for Velero has no available replica |
| `AuthentikBackupVolumeUnmounted` | warning | 15m | The same, for `authentik-backup-holder` |

The Velero alerts need Velero's metrics (`metrics.serviceMonitor.enabled: true` in its values). The backup job alerts sit beside their jobs: `vault/backup.yml`, `authentik/backup.yml`, `etcd-backup/prometheusrule.yml`, and in `apps/` the `config-backup`, `uptime-kuma` and `home-assistant` rules.

To drill the failure alerts end to end, create a Job from the backup CronJob under a name its rule matches, such as `config-backup-drill` or `etcd-backup-drill`, with the data volumes removed and the command replaced by `exit 1`. The alert fires five minutes after the Job fails and resolves once the Job is deleted. The other alerts wait on time passing, so post them to Alertmanager's `/api/v2/alerts` with their rule's labels and annotations and an `endsAt` a few minutes out. Check delivery on Alertmanager's `alertmanager_notifications_total{integration="slack"}` and `alertmanager_notifications_failed_total` counters. Every alert should send one firing and one resolved notification.

### Restore Tests

Defined in `restore-test/prometheusrule.yml`. They read the [restore test](restore-test.md)'s results from the Pushgateway and kube-state-metrics.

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

The `homelab-recovery-drills` group reads the results each [recovery drill](../runbooks/recovery-drills.md) pushes to the Pushgateway.

| Alert | Severity | For | Condition |
|-------|----------|-----|-----------|
| `RecoveryDrillStale` | warning | 1h | A drill kind has not passed in 100 days |
| `RecoveryDrillMissing` | warning | 1h | No result exists for a drill kind listed in the rule, which gets each kind once it first passes |

### Node Health

| Alert | Severity | For | Condition |
|-------|----------|-----|-----------|
| `HighNodeCPU` | warning | 15m | Sustained CPU above 85% |
| `HighNodeMemory` | warning | 15m | Memory usage above 90% |
| `NodeRootDiskFillingUp` | warning | 30m | Root filesystem above 80% full |
| `NodeDiskPressure` | critical | 5m | Root filesystem above 90% full |

These supplement the default kube-prometheus-stack node alerts, which use predictive thresholds. They select no job, so they also cover the Proxmox host (`instance="homelabpve01"`). The default alerts cover only the Kubernetes nodes. The chart's `KubePersistentVolumeFillingUp` rules watch each `proxmox-lvm` volume ([Proxmox CSI](proxmox-csi.md#volume-usage)).

The root filesystem holds container images, the journal and `local-path` volumes. `make k8s-node-disk` caps the journal at 1G and sets the kubelet to remove images unused for 7 days, and any unused image once the disk passes 75%, so images alone do not reach the 80% alert. kubeadm's default starts that cleanup only at 85%. The kubelet settings are `k8s_kubelet_config` in `ansible/playbooks/group_vars/all/vars.yml`, used by `kubeadm init` and merged into the cluster's `kubelet-config` ConfigMap, which joins and upgrades copy to each node.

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
| `ProxmoxCertificateExpiring` | warning | 1h | The API certificate expires in under 14 days, so its ACME renewal has been failing |
| `ProxmoxCertificateDataStale` | warning | 15m | `pve_certificate.prom` is over three hours old, or missing while the host is up |
| `ProxmoxThinPoolFillingUp` | warning | 15m | The `local-lvm` thin pool's data or metadata space is at least 80% used |
| `ProxmoxThinPoolFillingUp` | critical | 5m | The thin pool's data or metadata space is at least 90% used |
| `ProxmoxThinPoolDataStale` | warning | 15m | `lvm.prom` is over an hour old, or missing while the host is up |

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

### UniFi

Defined in `unpoller/prometheusrule.yml` from the UniFi controller's metrics ([unpoller](unpoller.md)). The internet alerts use the gateway's own checks, so a gateway reboot of two or three minutes stays inside their windows.

| Alert | Severity | For | Condition |
|-------|----------|-----|-----------|
| `UnpollerAbsent` | warning | 10m | The `unpoller` target is down or missing. The cause can be the pod, the API key or the pinned certificate |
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

Add a `PrometheusRule` beside the app it watches, or to `homelab-rules.yml` for cluster-wide rules. With `ruleSelectorNilUsesHelmValues: false`, Prometheus picks up rules in any namespace regardless of labels. Kured skips reboots while any warning or critical alert fires, so a new info-severity rule also goes into kured's `alertFilterRegexp` ([Kured](kured.md)).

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

The Loki ruler evaluates LogQL rules and sends their alerts to the same Alertmanager, so routing and silences apply unchanged. Add a ConfigMap in `monitoring` labelled `loki_rule: "true"` whose data keys are rule files in the Prometheus format with LogQL expressions. Set a `namespace` label on each rule, because log alerts carry only the labels the expression keeps.

| File | Alerts |
|------|--------|
| `infrastructure/loki/home-assistant-rules.yml` | `HomeAssistantLoginFailures`, `HomeAssistantIPBanned` ([Home Assistant](../apps/home-assistant.md#monitoring)) |
| `infrastructure/unpoller/loki-rules.yml` | `UniFiSecurityDetection`, `UniFiDeviceEvent`, `UniFiUnclassifiedEvent` ([UniFi](#unifi)) |

## Silencing Alerts

To silence an alert for a while, use the Alertmanager UI at `alertmanager.home.seneker.io`:

1. Open **Silences** > **New Silence**.
2. Add a matcher, such as `alertname = HighNodeCPU`.
3. Set a duration and comment.

Silences are not stored in Git. Both Alertmanager replicas hold them and keep them on disk, so they survive restarts and upgrades.
