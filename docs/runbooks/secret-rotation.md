# Secret Rotation

Rotate a credential at its authority and update its consumers in a planned order. Changing a Kubernetes Secret does not necessarily change an application's stored password or restart a process using an environment variable.

## Procedure

1. Find the Vault field, its ExternalSecrets and every consumer in the [secret inventory](../architecture/secrets.md). Note whether each application reads it at startup, reloads it, or stores its own copy in a database.
2. Open a working admin session as a way back, then create the replacement credential at its authority. Database, API and OIDC secrets can need a different order or a temporary overlap.
3. Export an authorized `VAULT_TOKEN` and patch one field; the helper prompts for the value without echoing it:

    ```bash
    make vault-put-secret SECRET_PATH=apps/vpn KEY=OPENVPN_PASSWORD
    ```

    The helper keeps the path's other keys and refuses an unsafe overwrite after a failed patch. A full `vault kv put` replaces every field at a path, so do not use it for a single-field rotation.

4. Wait for ESO or request an immediate refresh:

    ```bash
    kubectl annotate externalsecret -n <namespace> <name> \
      force-sync=$(date +%s) --overwrite
    kubectl get externalsecret -n <namespace> <name>
    ```

5. Reload or restart the consumers. Reloader restarts only workloads that opt in through annotations, so check those annotations or roll the workload out yourself.

    Values an Authentik blueprint reads through `!Env` (the OIDC client secrets and the Jellyfin LDAP bind password) change only when that blueprint is applied. Authentik applies a blueprint only when its file changes, so after Reloader restarts Authentik, apply the blueprint from **Customization → Blueprints**.
6. Test real logins and the requests that depend on the credential, then revoke the old credential if the authority supports it. A `SecretSynced` condition proves only that ESO synced the value.

## Bootstrap credentials

The `vault-aws-kms` Secret and the credentials needed to recover the backup store must stay available outside Vault. Do not revoke the only working KMS or backup credential before its replacement works. `make vault-init` saves the root and recovery material to a private local file. Keep it in the password manager and delete the local file once the stored copy is verified.

The [ExternalSecret manifests](../architecture/secrets.md#vault-path-structure) are the authoritative inventory of paths and properties. Recyclarr, Exportarr and other consumers read the media apps' keys from `apps/media`, so rotate each key at the app that issues it. Recyclarr's own server key, `recyclarr-api-key`, is the exception. Nothing else uses it, and Reloader restarts Recyclarr when it changes.
