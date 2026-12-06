# Authentik Emergency Bypass

What to do when Authentik goes down and proxy routes, OIDC logins or LDAP logins stop working.

## Impact Assessment

The embedded outpost proxies protected browser traffic. An outage can affect the full route, including paths that skip login. In-cluster Service access remains available if the backend is healthy.

| App Type | Impact |
|----------|--------|
| OIDC apps (Grafana, Argo CD) | **SSO login fails**. Use the local admin credentials below |
| Sonarr, Radarr, Prowlarr, Bazarr, qBittorrent, Tdarr, Goldilocks, Prometheus, Alertmanager | **Public route fails** while the proxy outpost is unavailable. Use local port forwarding during recovery |
| Homepage, Vault, Uptime Kuma | **No edge dependency**. Native authentication still applies where configured |
| Jellyfin | **Authentik account logins fail**, because the LDAP outpost checks them. The local administrator in `jellyfin-credentials` still works ([Jellyfin](../apps/jellyfin.md)) |

## Fallback: Local Admin Logins

Both OIDC apps keep a local account that bypasses Authentik entirely.

### Argo CD

```bash
kubectl -n argocd get secret argocd-initial-admin-secret \
  -o jsonpath="{.data.password}" | base64 -d; echo
```

Log in at `https://argocd.home.seneker.io` as `admin`. If the initial secret has been deleted, reset the password by patching `argocd-secret` with a bcrypt hash of the new password.

### Grafana

The admin credentials are synced from Vault into the `grafana-admin` Secret:

```bash
kubectl -n monitoring get secret grafana-admin \
  -o jsonpath="{.data.admin-password}" | base64 -d; echo
```

Log in at `https://grafana.home.seneker.io` using the "sign in with username" link below the OAuth button.

!!! warning "Recover credentials before rebuilding"
    Existing Kubernetes Secrets survive a Vault outage, so Grafana's current credential can still be retrieved. Argo CD's local admin credential is independent of Vault. A cluster rebuild is a different matter; see [Disaster Recovery](disaster-recovery.md).

## Scoped Access to a Proxy-Protected Backend

Bind a port-forward to loopback while recovering Authentik. For example:

```bash
kubectl -n monitoring port-forward --address 127.0.0.1 \
  svc/kube-prometheus-stack-prometheus 9090:9090
```

Open `http://127.0.0.1:9090`. For an *arr application, forward its Service and port and use its local login. Stop the port-forward when finished. This requires an administrator's Kubernetes credentials; the proxy is not involved. Keep public HTTPRoutes pointed at the outpost so recovery does not publish an unauthenticated service to the LAN.

## Debugging Authentik

```bash
# Check pod status
kubectl get pods -n auth

# Check Authentik server logs
kubectl logs -n auth -l app.kubernetes.io/name=authentik -c authentik --tail=100

# Check PostgreSQL
kubectl logs -n auth -l app.kubernetes.io/name=postgresql --tail=50

# Restart Authentik
kubectl rollout restart deployment -n auth authentik-server
kubectl rollout restart deployment -n auth authentik-worker
```

The chart deploys no Redis, and the task queue runs on PostgreSQL. If PostgreSQL is healthy and the server still fails, check that the `authentik-credentials` Secret is populated. A missing `AUTHENTIK_SECRET_KEY` crash-loops the server without an obvious error.

## Prevention

- The daily Velero backup includes the `auth` namespace.
- PostgreSQL data lives on an `nfs-client` PVC, and the `authentik-backup` CronJob dumps the database nightly.
- ServiceMonitors scrape the server and worker, and `AuthentikDown` fires when `authentik-server` has no available replica.
