# ADR-024: Vault Integrated Storage and Native Snapshots

## Status

Accepted

## Context

Vault ([ADR-007](007-vault-eso-secrets.md)) needs consistent recovery points taken on a schedule. A live copy of Vault's file storage backend on NFS is not a consistent recovery point. A quiesced copy is, but taking one interrupts Vault for every backup, and the backup process would need the rights to stop and restart Vault and pause GitOps.

Vault's integrated Raft storage takes consistent snapshots while Vault keeps serving, through `sys/storage/raft/snapshot`.

## Decision

Use Vault integrated Raft storage on a Proxmox disk ([ADR-040](040-proxmox-csi-volumes.md)), with one voter. Use native online snapshots instead of scheduled file-backend shutdown and copy operations. Keep AWS KMS auto-unseal and Kubernetes authentication.

Run a daily snapshot job that uses a short-lived Kubernetes-authenticated Vault token with read permission only on `sys/storage/raft/snapshot`. The job uploads to the existing S3 backup bucket, downloads the object again, and succeeds only when the version and SHA-256 match. It needs no Kubernetes administration or Vault root token. A 30-hour freshness alert detects missing successful backups.

Use a separate `vault-raft-snapshots/` prefix with 30-day current-object expiration; the bucket's noncurrent-version expiration still applies. This retention period does not establish an agreed recovery-point objective or immutability guarantee.

## Alternatives Considered

- **Scheduled file-backend shutdown and copy**: A working recovery path, but it makes every backup a service interruption and grants the backup process control over Vault availability and GitOps reconciliation.
- **Live file copies**: Avoid interruptions but do not provide a consistent recovery point.
- **Wait for a three-voter deployment**: Defers online snapshots unnecessarily. Replication and host failure tolerance remain separate capacity and placement work.

## Consequences

- One local Raft voter is not highly available. Losing its storage requires recovery from a snapshot. Increasing the replica count alone is not a valid HA rollout; every future voter needs its own storage, discovery and placement.
- Snapshot capture does not require stopping Vault or mounting its data volume. Direct offsite upload does not need the NAS or Garage, but depends on AWS connectivity and a working offsite credential.
- The job runs daily at 01:30 UTC. Current objects expire after 30 days, and old versions follow the bucket's 90-day noncurrent expiration.
- The restore tests restore the newest snapshot into a scratch Vault each month ([ADR-034](034-restore-testing.md)).
