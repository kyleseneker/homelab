#!/usr/bin/env bash
# Configure the restore test's canary AppRole after Vault initialization or recovery.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ "${1:-}" != "--connected" ]]; then
  exec "$ROOT/scripts/with-vault.sh" "$ROOT/scripts/vault-restore-test-auth.sh" --connected
fi
KV="${VAULT_KV_PATH:-homelab}"
ROLE=auth/approle/role/restore-test-canary
CREDENTIALS="$KV/infrastructure/restore-test"
CANARY="$KV/infrastructure/restore-test-canary"
vault status -format=json | jq -e '.initialized and (.sealed == false)' >/dev/null
vault auth list -format=json | jq -e '."approle/"' >/dev/null || vault auth enable approle
vault policy write restore-test-canary - <<POLICY
path "$KV/data/infrastructure/restore-test-canary" {
  capabilities = ["read"]
}
POLICY
vault write "$ROLE" \
  token_policies=restore-test-canary \
  token_no_default_policy=true \
  token_ttl=10m \
  token_max_ttl=10m \
  token_bound_cidrs=127.0.0.1/32 \
  secret_id_bound_cidrs=127.0.0.1/32 \
  secret_id_ttl=0 \
  secret_id_num_uses=0
if ! vault kv get "$CANARY" >/dev/null 2>&1; then
  VALUE="$(openssl rand -hex 16)" jq -n '{value: env.VALUE}' | vault kv put "$CANARY" - >/dev/null
fi
role_id="$(vault read -field=role_id "$ROLE/role-id")"
secret_id="$(vault kv get -field=vault_secret_id "$CREDENTIALS" 2>/dev/null || true)"
if [[ -z "$secret_id" ]] || ! SECRET_ID="$secret_id" jq -n '{secret_id: env.SECRET_ID}' |
    vault write -format=json "$ROLE/secret-id/lookup" - 2>/dev/null | jq -e '.data.secret_id_accessor' >/dev/null; then
  secret_id="$(vault write -f -field=secret_id "$ROLE/secret-id")"
fi
ROLE_ID="$role_id" SECRET_ID="$secret_id" jq -n '{vault_role_id: env.ROLE_ID, vault_secret_id: env.SECRET_ID}' |
  vault kv patch "$CREDENTIALS" - >/dev/null
echo 'Canary AppRole configured. The Vault restore test passes once a later snapshot holds it.'
