# ADR-027: Loki Chart from grafana-community

## Status

Accepted. Loki's storage is set by [ADR-038](038-loki-object-storage.md).

## Context

[ADR-011](011-observability-stack.md) runs Loki as a single binary from the `loki` Helm chart. The open-source chart has moved from the Grafana repository at `https://grafana.github.io/helm-charts` to the [grafana-community/helm-charts](https://github.com/grafana-community/helm-charts) repository. The chart that remains in the Grafana repository is maintained for Grafana Enterprise Logs and no longer follows open-source Loki releases ([migration guide](https://grafana.com/docs/loki/latest/setup/upgrade/upgrade-helm-to-community/)).

## Decision

Install Loki from the community chart at `https://grafana-community.github.io/helm-charts`, as a single `Monolithic` (single-binary) replica.

Take chart majors one at a time, each as its own change verified before the next. Renovate opens one pull request per major.

## Alternatives Considered

- **Stay on the Grafana repository's chart**: Needs no migration, but is maintained for an enterprise product this cluster does not run, and does not follow open-source Loki releases.
- **Render Loki from the bjw-s app-template chart (ADR-008)**: Removes the dependency on a third-party chart, but moves the Loki configuration, Services, probes and ServiceMonitor into this repository to maintain.
- **Loki Operator**: Its `LokiStack` resource targets distributed deployments, which ADR-011 rejected for this cluster's log volume.

## Consequences

- Chart majors are frequent, often more than one a month. Most change values or defaults, so each major needs its render reviewed against the README's upgrading notes.
- The values schema rejects unknown top-level keys. A leftover or misspelled key fails rendering rather than being ignored.
- Some community chart defaults shape this deployment:
  - Loki exits when its startup memberlist join fails. The memberlist Service therefore publishes not-ready addresses, so the single replica can join itself before it is ready.
  - The volume claim retention policy is `Retain`.
  - Loki's metrics use the `app_instance` label instead of `cluster`.
- Alloy still comes from the Grafana repository.
