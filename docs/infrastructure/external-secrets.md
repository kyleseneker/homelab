# External Secrets Operator

External Secrets Operator (ESO) syncs secrets from HashiCorp Vault into Kubernetes `Secret` objects, so a secret can rotate without a Git commit.

## Details

| Field | Value |
|-------|-------|
| Chart | `external-secrets` |
| Repository | <https://charts.external-secrets.io> |
| Version | 3.0.0 |
| Namespace | `external-secrets` |

## Key Configuration

- **CRDs**: Installed by the Helm chart (`installCRDs: true`)
- **PodDisruptionBudgets**: `maxUnavailable: 1` for the controller, webhook and cert controller

| Component | CPU Request | Memory Request | CPU Limit | Memory Limit |
|-----------|-------------|----------------|-----------|--------------|
| Controller | 25m | 32Mi | 100m | 128Mi |
| Webhook | 10m | 16Mi | 50m | 64Mi |
| Cert controller | 10m | 64Mi | 50m | 128Mi |

## Architecture

ESO uses three custom resources:

| Resource | Scope | Purpose |
|----------|-------|---------|
| `ClusterSecretStore` | Cluster | Defines the connection to Vault (auth method, server URL, KV path) |
| `ExternalSecret` | Namespace | Declares which Vault keys to sync into a K8s Secret |
| `Secret` | Namespace | Standard K8s Secret, created and managed by ESO |

A single `ClusterSecretStore` named `vault-backend` connects to Vault at `http://vault.vault.svc.cluster.local:8200`. It reads the `homelab` KV v2 mount and logs in through Kubernetes auth with the `external-secrets` role. It syncs in wave 1, after the chart, because nothing can report it ready before ESO's controller runs.

## How It Works

1. ESO authenticates to Vault with its service account token (Kubernetes auth method).
2. Each `ExternalSecret` names a Vault path and the keys to extract.
3. ESO fetches the values and creates or updates the target K8s `Secret`.
4. Every `ExternalSecret` in this repository refreshes hourly (`refreshInterval: 1h`).
5. If Vault is unavailable, existing K8s Secrets stay intact.

To add a secret for an app, follow [Adding an App](../runbooks/adding-an-app.md). To change one value, use `make vault-put-secret` ([Secret Rotation](../runbooks/secret-rotation.md)).

## Cluster Integration

ESO is its own Application in the ApplicationSet. The `ClusterSecretStore` is a supporting resource in the same Application's kustomize source, beside the Helm chart. Other apps carry their `ExternalSecret` resources the same way. These fail until Vault is initialized, and each Application's retry backoff handles that.

## Upstream Documentation

<https://external-secrets.io>
