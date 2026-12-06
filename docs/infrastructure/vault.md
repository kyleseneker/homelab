# HashiCorp Vault

HashiCorp Vault stores the cluster's secrets. Application and infrastructure secrets live in its KV v2 engine, and the External Secrets Operator syncs them into Kubernetes.

## Details

| Field | Value |
|-------|-------|
| Chart | `vault` |
| Repository | <https://helm.releases.hashicorp.com> |
| Version | 0.35.0 |
| Image | `hashicorp/vault:2.2.2` |
| Namespace | `vault` |

## Key Configuration

- **Mode**: Integrated Raft with one voter, so not highly available ([ADR-024](../decisions/024-vault-integrated-storage.md))
- **Storage**: Local-path PVC `vault-raft-data` (1Gi, protected from Argo pruning)
- **Seal**: AWS KMS auto-unseal (key: `alias/vault-unseal-homelab`)
- **UI**: Enabled at `vault.home.seneker.io`
- **Injector**: Disabled, since the External Secrets Operator delivers secrets
- **Resources**:
    - Requests: 50m CPU, 64Mi memory
    - Limits: 250m CPU, 256Mi memory

## Initialization

A new, empty Vault needs one-time initialization after its first deployment. Never
initialize restored or migrated data. Use the recovery runbook to restore a snapshot.

```bash
make vault-init
```

This runs `scripts/vault-init.sh`, which:

1. Initializes Vault with one recovery share and waits for it to auto-unseal through AWS KMS
2. Enables the `homelab` KV v2 secrets engine
3. Enables the Kubernetes auth method
4. Creates the ESO read policy and role

Then run `scripts/vault-snapshot-auth.sh` with an administrative Vault CLI session
to configure the read-only backup role, and `scripts/vault-restore-test-auth.sh` to
create the [restore test](restore-test.md#vault)'s canary AppRole. Repeat both after
rebuilding auth bindings.

Store the root token in a password manager. `vault operator generate-root` needs a valid Vault token as well as the recovery key, so the recovery key alone cannot replace a lost root token. Keep the root token or another administrative token usable. `enable_unauthenticated_access` is left unset on purpose.

!!! warning "Bootstrap dependency"
    The `vault-aws-kms` Kubernetes Secret must exist in the `vault` namespace before the Vault pod starts. See the [disaster recovery runbook](../runbooks/disaster-recovery.md#complete-cluster-rebuild) for the bootstrap procedure.

## Unsealing

Vault auto-unseals through AWS KMS on every pod restart.

Terraform provisions the KMS key and IAM credentials (`make aws-apply`). The credentials live in a manually created Kubernetes Secret, `vault-aws-kms` in the `vault` namespace. It is never committed to Git and must be recreated after a full cluster rebuild ([disaster recovery runbook](../runbooks/disaster-recovery.md#complete-cluster-rebuild)).

## Vault Path Structure

Secrets are organized under the `homelab` KV v2 mount:

- `infrastructure/`: platform component secrets (Garage, Velero, Authentik, Grafana and others)
- `apps/`: application secrets (VPN, Recyclarr, Exportarr, Homepage and others)

## Cluster Integration

Vault, cert-manager and the External Secrets Operator form the bootstrap layer everything else depends on. ESO authenticates to Vault with the Kubernetes auth method. The API server validates the ESO service account token, so no static credentials are needed.

!!! info "Internal traffic is plaintext"
    Vault's listener runs with `tls_disable = 1` inside the cluster. External access goes through the Gateway, which terminates TLS, but pod-to-pod traffic between ESO and Vault is plain HTTP. All of that traffic stays within the cluster network.

## Backup

`CronJob/vault-snapshot` saves a native online snapshot daily at **01:30 UTC** and
uploads it to `s3://velero-offsite-homelab/vault-raft-snapshots/`. It succeeds only
after downloading the object and matching its version and SHA-256. Its projected
service-account identity has only snapshot-read access, and its AWS credentials come
through ESO from the Velero offsite credential (`infrastructure/velero-offsite`). The
job holds no root token and no Kubernetes administration rights.

`restore-test-vault` restores the newest S3 snapshot into a scratch Vault on the
1st of each month ([Restore Test](restore-test.md#vault)).

Current snapshot objects expire after 30 days, and noncurrent versions follow the
bucket's 90-day rule. `VaultSnapshotStale` alerts after 30 hours without a successful
job. The daily interval is not an agreed RPO or RTO. Recovery is in
[Backup & Restore](../runbooks/backup-and-restore.md#vault-snapshots).

With one Raft voter, losing the node or its local volume means restoring from a
snapshot. Do not raise the replica count, since every replica would mount the one
`vault-raft-data` claim.

`scripts/vault-file-backup.py` and `scripts/vault-offsite-copy.py` handle only the
stale pre-Raft file-backend data. The first copies a file-backend Vault and refuses
any other backend. The second uploads such an archive to `vault-file-backups/` in the
offsite bucket. Neither applies to the running Raft deployment.

## Upstream Documentation

<https://developer.hashicorp.com/vault/docs>
