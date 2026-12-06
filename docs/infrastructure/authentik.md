# Authentik

Authentik provides identity for native OIDC clients, authenticates browser traffic through its proxy outpost, and checks Jellyfin sign-ins through its LDAP outpost.

## Details

| Field | Value |
|-------|-------|
| Chart | `authentik` |
| Repository | <https://charts.goauthentik.io> |
| Version | 2026.11.0 |
| Namespace | `auth` |
| Metrics | Server and worker on 9300, scraped through the chart's ServiceMonitors |

## Architecture

The server and worker use the bundled PostgreSQL with a 5Gi `nfs-client` PVC. The chart deploys no Redis. The single PostgreSQL instance and the outpost are availability dependencies, and a PodDisruptionBudget does not make them redundant.

`values.yml` pins the bundled PostgreSQL image to `17.12-bookworm`. The chart defaults to a Debian 13 (trixie) image, whose newer glibc changes the `en_US.utf8` collation the database was created with (version 2.36) and would require a full reindex. Change the base image only as a planned step that refreshes the collation version. The subchart's Bitnami FIPS setting is off because the official image does not use it.

### Upgrades

Upgrade one minor release at a time, as upstream requires, with a fresh `authentik-backup` dump before each step. Renovate updates the chart and the LDAP outpost image together. The worker applies migrations on startup, along with any blueprint whose file changed. Afterwards, check that every blueprint instance is `successful`, that the OIDC issuers still report `https://`, and that the blackbox probes for proxied routes still return their login redirect. Authentik honors forwarded headers only from `AUTHENTIK_LISTEN__TRUSTED_PROXY_CIDRS`, and the defaults cover the pod and node networks the Cilium Gateway connects from.

PostgreSQL stays on major 17, and Renovate holds it there. Change the major as part of the Authentik upgrade whose chart moves to it, by dump and restore, because a data directory from an older major does not start on a newer server.

1. Rehearse the dump and restore on a disposable drill cluster first ([ADR-037](../decisions/037-disposable-recovery-drills.md), [Recovery Drills](../runbooks/recovery-drills.md)).
2. Scale the server and worker to 0 and take a final `pg_dump`.
3. Move `/bitnami/postgresql/data` aside on the same PVC, so the new image initializes an empty directory. The chart sets `PGDATA` explicitly, so the 18 image's new default data path does not apply.
4. Bump `backup.yml` to the same major in the same change. `pg_dump` refuses to dump a newer server.
5. Restore with `pg_restore`, run `ANALYZE`, then scale back up.

The new cluster is also the point to move from bookworm to trixie, since a restore builds every index under the new collation.

The **Base URL** system setting holds `https://auth.home.seneker.io`. Authentik refuses to start without it. `AUTHENTIK_WEB__BASE_URL` in `values.yml` seeds it on a fresh install and is ignored once the setting has a value.

### Proxy Authentication

The public HTTPRoute points to `ak-outpost-authentik-embedded-outpost` in `auth` on port 9000. The outpost authenticates the browser and forwards the request to the provider's internal Service URL:

```text
Browser -> Cilium Gateway -> Authentik outpost -> backend Service
                                  |
                             Authentik login
```

**Protected web routes:** Sonarr, Radarr, Prowlarr, Bazarr, Tdarr, qBittorrent, Goldilocks, Prometheus and Alertmanager.

`blueprints-configmap.yml` declares one provider in `proxy` mode and one application for each route. It also owns the outpost's complete provider assignment and its Authentik URLs, `https://auth.home.seneker.io` for both the API and browser redirects. Forward-auth mode would need an auth subrequest from the gateway, so it is not used.

A proxy provider answers on exactly one hostname, its `external_host`, which is the route's `home.seneker.io` name. No cookie domain is configured, so each protected app gets its own per-host cookie; single sign-on across apps comes from the Authentik session at `auth.home.seneker.io`.

The *arr and qBittorrent proxy providers exempt their API, feed and ping paths from browser login. Their native authentication must stay enabled. The outpost is still in their network path. A successful login redirect shows that the auth entry point is reachable. It does not show that the backend is healthy.

Cross-namespace HTTPRoutes require `referencegrant.yml`. Cilium must permit both outpost egress and backend ingress. See [Adding an App to SSO](../runbooks/adding-app-to-sso.md).

### Native OIDC and Direct Routes

Grafana and Argo CD authenticate with dedicated OIDC providers, declared in the `oidc-clients.yaml` blueprint. The blueprint reads each client secret from `authentik-credentials` through `!Env`, so Authentik and the client share one Vault value. Authentik applies a blueprint only when its file changes, not when a restart brings a new `!Env` value, so apply the blueprint from **Customization → Blueprints** after changing one. Grafana accesses token/userinfo endpoints over the internal Service. Argo CD uses the external issuer `https://auth.home.seneker.io/application/o/argocd/` and trusts it through the system roots. Both retain local administrator login for recovery.

Each provider allows only its `home.seneker.io` callback. The issuer follows the hostname the client calls, so a client's configured issuer must match the Authentik name it uses. Argo CD caches the issuer for session checks: after changing `oidc.config`, restart `argocd-server`, or every sign-in loops back to the login page.

Jellyfin checks sign-ins against the LDAP outpost below, and Seerr signs people in through Jellyfin. Homepage, Vault and Uptime Kuma have direct routes with the native controls described in [Authentication & SSO](../architecture/auth.md). Grafana's internal Prometheus and Alertmanager data sources use Services directly, so protecting the public web routes does not interrupt metrics queries.

### LDAP Outpost

The `ldap.yaml` blueprint declares the `jellyfin-ldap` provider (base DN `dc=home,dc=seneker,dc=io`, cached bind and search, MFA support off), its `ldap-authentication-flow` bind flow, the `jellyfin` application, the `Jellyfin Users` group and the `jellyfin-ldap-bind` service account. The application admits `Jellyfin Users` and the bind account. The bind account holds the provider's `search_full_directory` permission, and the blueprint sets its password from `JELLYFIN_LDAP_BIND_PASSWORD` on every apply. The blueprint also declares the `ldap` outpost with no integration, so Authentik does not deploy it.

The bind flow identifies a user by username or email, accepts their password or an app password, and logs them in with a one-hour session. The outpost caches each successful bind for the length of that session, so a disabled account or changed password reaches Jellyfin within an hour. A login stage with `session_duration=seconds=0` turns the cache off. Jellyfin has its own flow so that MFA added to `default-authentication-flow` for browser sign-in does not reach LDAP binds, which cannot answer an MFA prompt with MFA support off.

`ldap-outpost.yml` deploys the outpost from Git instead. An Authentik-managed Deployment would sit outside Argo CD and fail the Kyverno label, limit and read-only filesystem policies. The image tag must match the chart version; Renovate groups the two. The outpost reaches the server over `http://authentik-server.auth.svc.cluster.local` and authenticates with the outpost token from `authentik-ldap-outpost`.

| Service port | Pod port | Purpose |
|--------------|----------|---------|
| 389 | 3389 | LDAP, plaintext; Cilium admits only the Jellyfin pod |
| 9300 | 9300 | `/outpost.goauthentik.io/ping` probes and Prometheus metrics |

LDAPS is not served. `AuthentikLdapOutpostDown` fires after five minutes without an available replica.

## Secrets

| Secret | Namespace | Keys |
|--------|-----------|------|
| `authentik-credentials` | `auth` | Authentik environment variables, PostgreSQL credentials, and the OIDC client secrets and LDAP bind password the blueprints read; see the ExternalSecret manifest |
| `authentik-ldap-outpost` | `auth` | `token` (the `ldap` outpost's API token) |
| `grafana-oidc-secret` | `monitoring` | `GRAFANA_OIDC_CLIENT_SECRET` |
| `argocd-secret` (merge) | `argocd` | `oidc.authentik.clientSecret` |

External Secrets Operator syncs these from Vault. Bootstrap credentials initialize the first account; changing a bootstrap environment variable does not serve as an ongoing password rotation mechanism.

## Post-Deploy Setup

Prerequisites: Authentik pods running in `auth`, DNS configured, and credentials populated in Vault.

1. Store each OIDC client secret and the LDAP bind password at their Vault paths using `make vault-put-secret` before the first start, because the blueprints read them when they import. The ExternalSecret manifests identify the paths and keys. Generate the bind password without `;`.
2. Sign in to `https://auth.home.seneker.io/if/admin/` with the bootstrapped administrator account. Use the initial setup flow only if the installation has not initialized an account.
3. Confirm the `edge-auth.yaml`, `oidc-clients.yaml` and `ldap.yaml` blueprints apply successfully, all nine providers exist in proxy mode, and the Grafana, Argo CD and `jellyfin-ldap` providers exist. ConfigMap data keys must end in `.yaml`.
4. Verify the outpost integration and the Service referenced by the routes exist. The repository does not declare the integration setup.
5. Copy the `ldap` outpost's token from **Applications → Outposts → View Deployment Info** into Vault as `infrastructure/authentik-ldap` `outpost-token`. Until then the `authentik-ldap` pod cannot start. A restored database keeps the token, so this is needed only when the outpost is created.
6. Ensure token claims contain the `authentik Admins` group expected by both OIDC clients.
7. Test a fresh browser login, native OIDC role mapping, an unauthenticated API request, and backend reachability separately. The [SSO runbook](../runbooks/adding-app-to-sso.md) gives the network checks.

## Recovery and Backups

`authentik-backup` runs at 01:45 UTC and writes a custom-format PostgreSQL dump to the `authentik-backups` NFS PVC. It publishes the archive only after `pg_dump` and an archive-list check succeed. A holder Deployment keeps the volume mounted for the daily Garage and weekly S3 backups. `AuthentikBackupStale` and `AuthentikBackupVolumeUnmounted` cover a stale dump and an unavailable holder, and the [restore test](restore-test.md) restores the dump into a scratch Postgres every night.

Recover from the dump with [Authentik PostgreSQL Recovery](../runbooks/backup-and-restore.md#authentik-postgresql-recovery), not from the raw PostgreSQL volume. The dump does not hold `AUTHENTIK_SECRET_KEY`, so preserve it separately.

During an Authentik outage, proxy routes can fail. Use the [emergency bypass runbook](../runbooks/authentik-emergency-bypass.md) for local admin login and loopback port-forwarding without changing public routes.
