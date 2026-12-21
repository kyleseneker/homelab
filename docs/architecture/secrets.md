# Secret Management

How secrets reach workloads: HashiCorp Vault holds them, the External Secrets Operator (ESO) syncs them into Kubernetes ([ADR-007](../decisions/007-vault-eso-secrets.md)), and the API server encrypts them in etcd.

## Overview

Vault stores every secret value in a KV v2 engine. ESO pulls them into Kubernetes as native `Secret` objects and refreshes them hourly.

```mermaid
flowchart LR
    operator["Operator"] -->|"vault kv put"| vault["HashiCorp Vault\n(KV v2 engine)"]
    vault -->|"K8s auth"| eso["External Secrets\nOperator"]
    eso -->|"creates / syncs"| secret["K8s Secret\n(cluster-only)"]
    secret --> app["Application Pod"]
```

### How It Works

1. Secrets are stored in Vault under the `homelab/` KV v2 mount
2. A `ClusterSecretStore` connects ESO to Vault using Kubernetes auth (no static tokens)
3. `ExternalSecret` resources in each namespace declare which Vault path and keys to sync
4. ESO fetches values from Vault every hour and creates or updates the corresponding K8s `Secret`
5. Pods consume the secrets as environment variables or volume mounts, as with any Kubernetes Secret

## Components

| Component | Namespace | Purpose |
|-----------|-----------|---------|
| [Vault](../infrastructure/vault.md) | `vault` | Secrets backend (KV v2 engine, one Raft voter, local storage) |
| [External Secrets Operator](../infrastructure/external-secrets.md) | `external-secrets` | Syncs Vault secrets into K8s Secret objects |
| ClusterSecretStore `vault-backend` | Cluster-scoped | ESO's connection to Vault |
| ExternalSecret | Various | Per-secret declaration of what to sync from Vault |

## Vault Path Structure

All secrets live under the `homelab` KV v2 mount, organized by layer. The ExternalSecret manifests define the exact properties.

| Vault path (under `homelab/`) | Target Secret | Namespace |
|---|---|---|
| `infrastructure/alertmanager-heartbeat` | `alertmanager-heartbeat` | `monitoring` |
| `infrastructure/alertmanager-slack` | `alertmanager-slack-webhook` | `monitoring` |
| `infrastructure/argocd-notifications-slack` | `argocd-notifications-secret` | `argocd` |
| `infrastructure/argocd-oidc` | `argocd-secret`; `authentik-credentials` | `argocd`; `auth` |
| `infrastructure/authentik` | `authentik-credentials` | `auth` |
| `infrastructure/authentik-ldap` | `authentik-credentials`, `authentik-ldap-outpost` | `auth` |
| `infrastructure/cert-manager-route53` | `route53-dns01-credentials` | `cert-manager` |
| `infrastructure/etcd-backup` | `etcd-backup-credentials` | `backups` |
| `infrastructure/garage` | `garage-secrets`; `velero-local-credentials`; `loki-s3-credentials` | `garage`; `backups`; `monitoring` |
| `infrastructure/grafana` | `grafana-admin` | `monitoring` |
| `infrastructure/grafana-oidc` | `grafana-oidc-secret`; `authentik-credentials` | `monitoring`; `auth` |
| `infrastructure/proxmox-csi` | `proxmox-csi-config` | `proxmox-csi` |
| `infrastructure/restore-test` | `restore-test-aws`, `restore-test-vault` | `backups` |
| `infrastructure/restore-test-canary` | `restore-test-vault` | `backups` |
| `infrastructure/unas-snmp` | `unas-snmp` | `monitoring` |
| `infrastructure/unpoller` | `unpoller` | `monitoring` |
| `infrastructure/velero-offsite` | `velero-offsite-credentials`; `vault-snapshot-offsite` | `backups`; `vault` |
| `apps/home-assistant` | `home-assistant-prometheus`; `restore-test-home-assistant` | `home-automation`; `restore-sandbox` |
| `apps/jellyfin` | `jellyfin-credentials`, `homepage-secrets` | `media` |
| `apps/media` | `media-api-keys`, `sonarr-env`, `radarr-env`, `prowlarr-env`, `bazarr-env`, `exportarr-secrets`, `recyclarr-secrets`, `unpackerr-secrets`, `homepage-secrets` | `media` |
| `apps/opensubtitles` | `opensubtitles-credentials` | `media` |
| `apps/qbittorrent` | `qbittorrent-credentials` | `media` |
| `apps/seerr` | `seerr-api-key`, `homepage-secrets` | `media` |
| `apps/tdarr` | `tdarr-api-key` | `media` |
| `apps/unpackerr` | `unpackerr-secrets`, `qbittorrent-credentials`, `homepage-secrets` | `media` |
| `apps/vpn` | `vpn-credentials` | `media` |

`restore-test-home-assistant` is a ClusterExternalSecret that exists only while the [restore test](../infrastructure/restore-test.md) has its sandbox; it carries Home Assistant's backup encryption key.

Two Argo CD Secrets are shared with other writers. `argocd-secret` comes from the bootstrap and also holds Argo CD's own keys, so its ExternalSecret uses `creationPolicy: Merge`. `argocd-notifications-secret` is left out of the bootstrap render and its ExternalSecret uses `CreateOrMerge`, because a server-side apply of the empty upstream Secret would strip the merged Slack token.

Sonarr, Radarr and Prowlarr take the shared API keys from Vault through injected environment variables. Bazarr and other apps that generate credentials on first boot have no tested adoption path. `make media-keys-adopt` copies existing application keys into Vault without printing them or overwriting sibling fields.

## Workflow

```mermaid
flowchart TD
    writeVault["1. Write secret to Vault\nmake vault-put-secret"] --> esoSync["2. ESO syncs on next interval\n(1 hour, or forced)"]
    esoSync --> secretCreated["3. K8s Secret created/updated"]
    secretCreated --> reloader["4. Reloader restarts pods\n(if annotated)"]
```

Reloader restarts only workloads that opt in through annotations; others need a deliberate rollout. [Secret Rotation](../runbooks/secret-rotation.md) covers writing a value and forcing a sync, and [Adding a New Application](../runbooks/adding-an-app.md) covers the ExternalSecret for a new app.

## Encryption at Rest

The API server encrypts every Secret before storing it in etcd ([ADR-036](../decisions/036-etcd-secret-encryption.md)). Its KMS v2 provider is the `aws-encryption-provider` static pod on the control-plane node, which wraps the data keys with an AWS KMS key that never leaves AWS. etcd, its snapshots and their offsite copies hold only ciphertext for Secrets. Other resources, ConfigMaps included, are stored in plaintext, so credentials belong in Secrets.

Encryption covers etcd and nothing else. Anything that reads Secrets through the API gets plaintext, including Velero backups of included namespaces and anyone with `get secrets` access. The nightly etcd restore test fails if any Secret in a snapshot is stored unencrypted.

The `k8s_control_plane` role manages the plugin, its credentials and the encryption configuration; `make k8s-control-plane` applies them. The [disaster recovery runbook](../runbooks/disaster-recovery.md#etcd-encryption-key-or-credential-loss) covers a lost key or credential.

## Disaster Recovery

### Vault Backup

Vault uses local Raft storage with daily native S3 snapshots, verified by downloading and comparing each upload. The [restore test](../infrastructure/restore-test.md#vault) restores the newest snapshot monthly and unseals it with the production KMS key. The KMS key unlocks existing encrypted data; it does not recreate lost secrets.

Keep KMS credentials, recovery keys, backup-store credentials and required administrator access outside Vault. A restore cannot depend on ESO reading secrets from the Vault instance that is not yet restored. Reconnect or restore the correct data directory before starting recovery; initialize only an intentionally new backend or the empty native-snapshot target described in the recovery runbook.

See the [disaster recovery runbook](../runbooks/disaster-recovery.md) for the ordered procedure and the [backup runbook](../runbooks/backup-and-restore.md) for data-coverage limitations. Terraform state may also contain sensitive AWS access keys even though its outputs are marked sensitive; protect the state backend.
