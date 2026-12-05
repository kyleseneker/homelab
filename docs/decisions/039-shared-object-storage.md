# ADR-039: Run Garage as Shared Object Storage in Its Own Namespace

## Status

Proposed

## Context

[ADR-025](025-garage-velero-local-backups.md) brought in Garage as Velero's local backup target, so it runs in the `backups` namespace beside Velero, the etcd backup and the restore tests. [ADR-038](038-loki-object-storage.md) made Loki a second tenant with its own bucket, key and quota. Garage now serves a running workload as well as backups, but everything around it still treats it as part of the backup system:

- Every pod in `backups` can reach Garage's S3 and admin ports, including jobs that never use it.
- Garage's admin token and every tenant's key sit in a Secret in `backups`. Anything that may create pods in a namespace can mount its Secrets, and the restore test's account may create pods there. Only an admission policy confines that account to its sandbox.
- Garage has one admin token, and it can do everything. The setup job holds it.
- Nothing shows how full a bucket is. Garage's metrics have no per-bucket usage, so Loki filling its quota would show up only when its flushes start failing.

## Decision

- **Namespace**: Garage, its volumes, its secrets and its setup job move to a `garage` namespace, named after the product like the cluster's other platform services (`vault`, `kyverno`, `cert-manager`). Of the backup tools, only Velero's cluster-wide account can reach it. Velero skips the namespace's volumes, as it skips `backups` today, so Garage's data is never copied into itself or offsite.
- **Tenants**: Each consumer gets its own bucket and an access key that works only on that bucket, with read and write rights but not ownership. A bucket gets a quota when its consumer does not bound its own growth. The setup job's tenant list is the one place tenants are declared, and their keys come from Vault.
- **Network**: The namespace denies ingress by default. Each tenant's pods may reach the S3 port. Only Prometheus may reach the admin port from outside the namespace, to scrape metrics.
- **Admin tokens**: The full admin token stays with the setup job. Anything else that reads the admin API gets its own token, scoped to the endpoints it calls.
- **Usage**: A scheduled job reads each bucket's size and quota from the admin API and pushes them to the Pushgateway, as the restore tests do. An alert fires when a bucket passes 80% of its quota.
- **Move**: The volumes are rebound in the new namespace, not copied. Velero's local location and Loki point at the new endpoint.

## Alternatives Considered

- **Stay in `backups`**: Nothing to move, but the namespace and its policies keep describing a backup component, and every new tenant comes to depend on the backup namespace.
- **One Garage instance per tenant**: The strongest isolation, but it doubles the stateful services, volumes and upgrades on one host, and both instances would still share the NAS.
- **A namespace named for the role (`object-storage`)**: Would survive a change of product, as when ADR-025 replaced MinIO, but breaks with how the cluster names its other platform services. A replacement store would get its own namespace and migration anyway.
- **A shared namespace for platform infrastructure**: Fewer namespaces, but it would put Garage's admin token beside every other component's credentials, under one set of policies and permissions.
- **A long-running exporter for bucket usage**: Gives continuous series, but adds an always-on service that holds an admin token, for numbers that change slowly.

## Rationale

- **Production pattern**: A shared object store is a platform service with its own boundary, and tenants are separated by credentials and quotas, as buckets and IAM policies separate them in S3.
- **Least privilege**: Garage's Secrets are out of reach of the namespace-scoped backup tools by construction, not by an admission policy. Only consumers reach the S3 port, only monitoring reaches the admin port, and every key and token is limited to what it needs.
- **Early warning**: The usage alert turns a full bucket from failed writes into a warning that arrives while there is still room.

## Consequences

- The move stops Garage for a few minutes. Velero's local backups and Loki's flushes wait, so it runs outside the nightly backup and restore-test window, and Loki's write-ahead log holds new logs until Garage is back.
- Garage remains one node with its data on the NAS. An outage affects every tenant at once.
- Garage's metadata volume is `local-path`, so Garage stays pinned to the node that holds it.
- Runbooks and recovery procedures that name the old endpoint change with it.
- Bucket usage is only as fresh as the job's last run.
