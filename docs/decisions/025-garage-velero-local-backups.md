# ADR-025: Garage for Local Velero Backups

## Status

Accepted. Garage's namespace and its role as shared object storage for other tenants are set by [ADR-039](039-shared-object-storage.md).

## Context

[ADR-013](013-backup-strategy.md) chose standalone MinIO on an NFS-backed PVC as Velero's local S3-compatible target, for the daily stateful backups (7-day retention) and the weekly full-cluster backups (30-day retention). The weekly offsite backup uses a separate S3 location.

MinIO's community repository states that it is no longer maintained and that the community edition is distributed as source code only, without pre-compiled releases ([README](https://github.com/minio/minio#readme)). The `quay.io/minio/minio` and `quay.io/minio/mc` tags can no longer be pulled from quay.io or Docker Hub, so a MinIO Pod rescheduled onto a node without the image cached cannot start.

## Decision

Replace MinIO with [Garage](https://garagehq.deuxfleurs.fr/), an actively maintained AGPL-3.0 S3-compatible object store with official `dxflrs/garage` images. Garage implements the operations Velero and Kopia rely on, including path-style requests, ListObjectsV2, DeleteObjects and multipart uploads ([S3 compatibility](https://garagehq.deuxfleurs.fr/documentation/reference-manual/s3-compatibility/)).

Run one Garage node with the repository's app-template chart (ADR-008) and a pinned official image:

- Store metadata with the SQLite engine on a Proxmox disk ([ADR-040](040-proxmox-csi-volumes.md)). Garage does not checksum its metadata; its documentation reports LMDB corruption after unclean shutdowns and recommends SQLite as the more robust engine ([deployment guidance](https://garagehq.deuxfleurs.fr/documentation/cookbook/real-world/)). Keeping the embedded database off NFS also avoids network-filesystem locking.
- Write automatic metadata snapshots (`metadata_auto_snapshot_interval`) to a separate `nfs-client` volume (`metadata_snapshots_dir`), so losing the node does not lose the object index.
- Store object data on `nfs-client` storage. Garage checksums data blocks itself.
- Use `replication_factor = 1`.

Garage is Velero's `local` location, with path-style access, and the target of the daily and weekly local schedules. Bucket credentials come from Vault through External Secrets (ADR-007). The offsite location and the retention periods stay as ADR-013 sets them.

## Alternatives Considered

- **Keep MinIO, built from source**: Preserves MinIO's behavior, but makes this repository responsible for building and patching images of a project whose maintainers have stopped community releases.
- **SeaweedFS**: Apache-2.0 with an official Helm chart and S3 gateway, but runs master, volume and filer services to serve one backup bucket.
- **Rook-Ceph object storage**: Popular for distributed storage, and its gateway serves S3, but ADR-006 already rejected it for this single-host cluster. It would move local backups from the NAS onto VM disks on the same host as the workloads they protect, replicate across VMs that share one failure domain, and need per-node storage daemons and dedicated disks. Revisit with ADR-006 once multiple physical hosts exist.
- **Offsite S3 only**: Removes the local target, but every restore would download from AWS and depend on internet access, abandoning ADR-013's local-plus-offsite strategy.

## Consequences

- Garage's documentation reserves a replication factor of 1 for test deployments. The local copy has no redundancy; the offsite S3 location remains the durable copy.
- Garage does not implement bucket versioning or object lock, so the local target provides no immutability.
- Garage runs one replica, so local backups are unavailable while it restarts, as it does when its node drains. Losing the metadata volume requires restoring the latest metadata snapshot alongside the NFS data.
- Garage documents restic, Borg and Duplicity but not Velero or Kopia. The nightly restore tests through Garage are the compatibility evidence ([ADR-034](034-restore-testing.md)).
- Garage's own Helm chart lives in its source repository rather than a chart repository. Deploying with app-template avoids that dependency but makes this repository own Garage's configuration file.
- Loki also keeps its chunks and index in Garage, in its own bucket with a quota ([ADR-038](038-loki-object-storage.md)). While Garage is down, Loki's flushes wait along with local backups.
