# ADR-038: Store Loki's Chunks in Garage and Its Write-Ahead Log on Local Disk

## Status

Accepted

## Context

Loki runs as a single binary ([ADR-011](011-observability-stack.md)) with everything on one `nfs-client` volume: the write-ahead log, the TSDB index, the chunks in Loki's filesystem object store, and the compactor's working files.

The NAS and the router install firmware updates on their own overnight, and each reboot pauses NFS I/O for minutes ([ADR-006](006-nfs-local-path-storage.md)). After one such pause the write-ahead log was left holding a stale NFS file handle. From then on Loki failed most pushes and Alloy dropped those batches, for about a week until a restart cleared it, and no alert fired.

Grafana's guidance points the same way:

- The write-ahead log belongs on a dedicated persistent volume that the pod reattaches to after a restart, and that holds nothing else ([WAL docs](https://grafana.com/docs/loki/latest/operations/storage/wal/)).
- The filesystem object store is not supported for production. Chunks and the index belong in object storage ([filesystem store](https://grafana.com/docs/loki/latest/operations/storage/filesystem/)).
- Community reports show the same "stale NFS file handle" checkpoint error from Loki on NFS.

The cluster already keeps SQLite databases and Prometheus's TSDB off NFS for the same class of reason, and Garage keeps its own metadata on `local-path` ([ADR-025](025-garage-velero-local-backups.md)). Garage is also an S3-compatible object store the cluster already runs, with its data on the NAS.

## Decision

Follow Grafana's production layout: chunks and the index in object storage, the write-ahead log on local disk.

- **Object storage**: Loki stores chunks, the TSDB index and delete requests in a dedicated `loki` bucket in Garage. Its access key works only on that bucket, and a bucket quota keeps logs from crowding out the Velero backups that share Garage. The schema keeps its version and index period; only the store changes. At cutover the existing chunks and index are copied into the bucket, so retained history survives the move.
- **Local disk**: the write-ahead log and Loki's working directories (the TSDB head and cache, and the compactor's scratch space) move to a `local-path` volume. Loki stays one replica, pinned to that node the way Prometheus is.
- **Retention**: 7 days, enforced by the compactor against the bucket.
- **Alerts**: `AlloyLogsDropped` covers ingestion loss. New alerts cover failed chunk flushes, which is also how a full bucket shows up, and a compactor that stops completing runs. The alerts on the NFS volume's usage go away with the volume.

## Alternatives Considered

- **Move only the write-ahead log to local disk**: Fixes the failure that happened, but keeps the filesystem object store Grafana does not support, and leaves flushes and compaction exposed to the same NFS pauses.
- **Put everything on local disk**: No object store to run, but losing the node loses every retained log, and the filesystem object store is still the unsupported part.
- **AWS S3**: Durable and offsite, but every flush would depend on internet access, and the logs, audit events included, would leave the house.
- **MinIO or another object store**: Another stateful service to run when Garage already provides the same API.
- **Simple scalable mode**: Needs object storage anyway, and adds read, write and backend pods that one host gains little from. Revisit with more hosts.

## Rationale

- **Supported layout**: This is the arrangement Grafana documents for production, scaled down to one replica.
- **An NFS pause no longer breaks ingestion**: Pushes land in the write-ahead log on local disk and in memory. Flushes to Garage wait out a pause and retry, instead of the log itself failing.
- **Nothing new to run**: Garage already exists, and the bucket and key follow the pattern its setup job uses for Velero.
- **Bounded blast radius**: The quota keeps a log burst from filling the store that holds the local backups.

## Consequences

- Loki is tied to one worker. If that node is lost, logs not yet flushed from the write-ahead log are lost; flushed logs survive in Garage, and a replacement pod starts with an empty log.
- Velero no longer captures Loki's data, because it backed up the NFS volume and does not back up Garage. Logs are operational data with a 7-day retention, so they are not backed up.
- A long Garage outage holds chunks in memory and in the write-ahead log until flushes succeed, so Loki's memory grows with the outage.
- Loki cannot start while Garage is unreachable: its compactor exits during startup, so a Loki restart during a Garage outage crash-loops until Garage returns.
- `local-path` volumes report no capacity series, so node disk alerts cover the write-ahead log's volume.
- The cutover stops Loki while the chunks are copied. Alloy retries for a few minutes before dropping batches, so a short window may lose some logs and fire `AlloyLogsDropped`.
