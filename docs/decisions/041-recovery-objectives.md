# ADR-041: Recovery Objectives

## Status

Accepted

## Context

Backups ([ADR-013](013-backup-strategy.md)), restore tests ([ADR-034](034-restore-testing.md)) and recovery drills ([ADR-037](037-disposable-recovery-drills.md)) show what can be recovered and how long it takes. Nothing says how much data loss or downtime is acceptable. Each schedule is whatever its job was given when it was built, so there is no way to tell whether a schedule is too sparse, an alert too loose or a drill too slow.

What the copies allow today:

- Application databases are dumped to the NAS daily, and Velero copies the dumps to Garage daily and to S3 weekly. Losing the NAS can lose a week of application data.
- Vault and etcd upload a snapshot to S3 daily.
- Home Assistant and Tdarr write their own archives at times they choose, up to a day before the dump window picks them up.
- Prometheus history, logs, Alertmanager silences and the media library have no independent copy.

What recovery takes, as measured:

- The restore test brings each application back from its local or offsite copy in one to fourteen minutes, most of it application startup.
- The control-plane drill recovers a control plane from an etcd snapshot in minutes.
- The rebuild drill recovered the cluster, Vault and applications from the offsite copies alone in under two hours, including the time spent fixing the bootstrap faults it found.

Every recovery larger than one application starts from credentials exported from HCP Terraform, so an HCP outage stops it.

AWS's reliability guidance sets recovery objectives from the impact of downtime and data loss, groups workloads into tiers with an objective each, and notes that a workload cannot recover faster than the services it depends on ([REL13-BP01](https://docs.aws.amazon.com/wellarchitected/latest/reliability-pillar/rel_planning_for_recovery_objective_defined_recovery.html)).

## Decision

**Tiers.** Data is grouped by what depends on it and how hard it is to recreate.

| Tier | Data | Why |
|---|---|---|
| 1 — Platform | Vault, Authentik, cluster state | Every application gets its credentials from Vault, and every application behind forward authentication needs Authentik's outpost |
| 2 — Household | Databases and settings of Home Assistant, Jellyfin, Seerr, Sonarr, Radarr, Prowlarr, Bazarr, Tdarr and Uptime Kuma | Configuration built by hand and household history, slow or impossible to recreate |
| 3 — Rebuildable | Prometheus history, logs, Alertmanager silences, Grafana's unprovisioned settings, Jellyfin's artwork and metadata, Recyclarr, qBittorrent and Gluetun state, the media library | Diagnostic, cached, declared in Git or re-acquirable |

**Scenarios.**

- **Application loss**: one application's data is lost or corrupted. The cluster and the NAS are intact.
- **Host loss**: the Proxmox host, or every cluster VM and Proxmox disk, is lost. The NAS and the internet connection are intact. Control-plane loss is the smaller case of this one.
- **Site loss**: the host and the NAS are both lost, and only the offsite copies remain.

**Objectives.** The recovery point objective (RPO) is the most data a failure may lose. The recovery time objective (RTO) runs from the start of recovery until the tier serves again. Detecting the failure and replacing hardware are outside it.

| Scenario | Tier 1 RPO | Tier 1 RTO | Tier 2 RPO | Tier 2 RTO |
|---|---|---|---|---|
| Application loss | 1 day | 1 hour | 1 day | 1 hour |
| Host loss | 1 day | 2 hours | 1 day | 4 hours |
| Site loss | 1 day | 4 hours | 1 day | 1 day |

Tier 3 has no objective. Its loss is accepted, and Git, the applications and re-acquisition rebuild it.

**Holding to them.**

- Every tier 1 and tier 2 copy is made daily, on site and offsite. An alert fires when one daily copy is missed.
- Archives an application writes itself are made shortly before Velero copies them, on the application's schedule or at the dump job's request, so the copy Velero takes is hours old, not a day.
- Restore test durations show the application-loss RTO. Each rebuild drill records when tier 1 and tier 2 were serving again, and a drill that misses the site-loss RTO fails.
- A new application is assigned a tier when it is added.

## Alternatives Considered

- **No objectives**: The current state. Schedules, alerts and drills have nothing to be measured against.
- **One objective for all data**: Simpler, but it either over-protects metrics and logs or under-protects Vault and Authentik, and it ignores the order recovery must follow.
- **Sub-day RPO**: Continuous replication, such as PostgreSQL WAL archiving for Authentik or Litestream for the SQLite databases, would cut data loss to minutes. Each adds a component per database for data that changes a few times a day.
- **Weekly offsite copies for tier 2**: A site loss could lose a week of household data. Daily copies cost little more, because Kopia uploads only changed blocks.
- **An offsite copy of the media library**: Several terabytes in S3 would be the largest recurring cost in the homelab and the slowest restore. The PVR applications' databases, which are tier 2, can re-acquire it, and the planned NAS mirror covers a drive failure.

## Rationale

- **Tiers follow recovery order.** The rebuild drill showed that nothing behind forward authentication works until Authentik's database is restored, and nothing gets credentials until Vault is. Tier 2 cannot recover faster than tier 1.
- **One day matches the data.** Tier 1 and tier 2 data changes a few times a day, and the daily jobs already exist. Meeting the objective changes the offsite cadence and two archive times, not the design.
- **The RTOs leave margin over measured times.** A real recovery is unrehearsed, may start at night and has no drill preparation. Application restores take minutes against an hour, and the rebuild drill took under two hours against four for tier 1.
- **Hardware is outside the RTO.** The objectives cover what the design controls. A [second compute host](../roadmap/phase-4-compute-and-storage.md#41-add-a-second-compute-host) is what shortens a host loss in practice.

## Consequences

- The offsite Velero schedule runs daily, so S3 holds a month of daily restore points, and its freshness alert fires after one missed day.
- Home Assistant's automatic backups run in the evening, before Velero's daily copies. Tdarr archives only at midnight, so the dump job asks it for a fresh archive through its API.
- Bazarr takes its API key from Vault, as Sonarr, Radarr and Prowlarr do, so Git and Vault rebuild its `config.yaml` without a backup.
- A host or site loss loses metrics history, logs and silences. A lost media library comes back only by re-downloading it.
- Rebuild drill evidence records when tier 1 and tier 2 served again as well as the total.
- Until recovery credentials are held outside the homelab and HCP, the host-loss and site-loss objectives hold only while HCP Terraform is available.
- An application whose data cannot be re-acquired, such as photos or documents, is at least tier 2 and needs its own offsite copy.
