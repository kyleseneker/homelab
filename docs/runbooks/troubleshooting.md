# Troubleshooting

Symptoms seen in this cluster, how to diagnose them and how to fix them.

## General Debugging

Start any investigation with these commands:

```bash
# Pod status overview
kubectl get pods -n <namespace>

# Detailed pod information and events
kubectl describe pod -n <namespace> <pod>

# Pod logs (current instance)
kubectl logs -n <namespace> <pod> [-c <container>]

# Pod logs (previous crashed instance)
kubectl logs -n <namespace> <pod> --previous

# Recent events sorted by time
kubectl get events -n <namespace> --sort-by=.lastTimestamp
```

## Argo CD Sync Issues

### App Stuck in "Progressing"

The application reports `Progressing` but never reaches `Healthy`.

**Possible causes:**

- A CRD the application depends on is missing. Nothing orders Applications, so check whether the app that owns the CRD has synced
- Failed health checks from misconfigured readiness or liveness probes
- Pods stuck in `Pending` due to insufficient node resources

**Diagnosis:**

```bash
kubectl get application -n argocd <app-name> -o yaml
kubectl get pods -n <namespace> -l app.kubernetes.io/instance=<app-name>
kubectl describe pod -n <namespace> <pod>
```

### App Shows "OutOfSync" but Is Healthy

The application is running correctly but Argo CD reports it as out of sync.

**Possible causes:**

- Server-side apply drift, where fields that controllers manage, such as defaulted values, differ from Git
- Missing `ignoreDifferences` configuration for fields that are legitimately modified at runtime

**Resolution:**

Check which fields are out of sync in the Argo CD UI (App > Diff). If the drift is expected, add a `resource.customizations.ignoreDifferences` entry for that kind to `argocd-cm` in `k8s/components/argocd/kustomization.yml`. The ApplicationSet generates every Application, so an `ignoreDifferences` block added to one Application's spec is reverted.

### An Argo CD Sync Fails on Every Resource at Once

`error validating options: --force cannot be used with --server-side` means a sync was started with the force option against an Application that uses `ServerSideApply`. Every resource fails, not just the one being changed.

Removing the `operation` field does not stop it, because the original operation keeps retrying. Restart the application controller:

```bash
kubectl -n argocd rollout restart statefulset argocd-application-controller
```

### `kubectl scale` Is Reverted Within Seconds

Self-heal puts the replica count back from Git. Removing `syncPolicy.automated` from the Application does not stick, because the ApplicationSet controller restores the generated spec.

Change the replica count in Git. To stop a workload for maintenance, such as releasing a volume, pause its Application instead. The ApplicationSet preserves the `argocd.argoproj.io/skip-reconcile` annotation:

```bash
kubectl -n argocd annotate application <app-name> argocd.argoproj.io/skip-reconcile=true
# ... scale and do the work ...
kubectl -n argocd annotate application <app-name> argocd.argoproj.io/skip-reconcile-
```

Remove the annotation when the work is done. Nothing removes it for you.

## Pod CrashLoopBackOff

The pod starts, crashes, and Kubernetes keeps restarting it with increasing backoff delays.

**Diagnosis:**

```bash
kubectl logs -n <namespace> <pod> --previous
kubectl describe pod -n <namespace> <pod>
```

**Common causes:**

| Cause | Symptoms in Logs |
|-------|-----------------|
| Missing secret | `Error: secret "<name>" not found` or env var is empty |
| Configuration error | Application-specific error messages at startup |
| Resource limits too low | `OOMKilled` in pod events |

## Volume Mount Issues

### NFS Timeouts

Pods are stuck in `ContainerCreating` with mount errors referencing the NFS server.

**Diagnosis:**

```bash
# Verify NAS is reachable
ping 192.168.10.10

# Check NFS provisioner pod
kubectl get pods -n nfs-provisioner
kubectl logs -n nfs-provisioner -l app=nfs-subdir-external-provisioner
```

### PVC Stuck in Pending

A PersistentVolumeClaim remains in `Pending` state and is never bound.

**Diagnosis:**

```bash
kubectl describe pvc -n <namespace> <pvc-name>
kubectl get storageclass
kubectl logs -n nfs-provisioner -l app=nfs-subdir-external-provisioner
```

**Common causes:**

- NFS provisioner pod is not running
- The `nfs-client` StorageClass does not exist
- NAS NFS exports are misconfigured or unreachable

A `proxmox-lvm` claim stays `Pending` until a pod uses it. That StorageClass waits for the first consumer, so this is expected.

### Permission Issues

Applications report permission denied errors when accessing files on NFS volumes.

**Resolution:**

Check that the `PUID` and `PGID` values in the `media-env` ConfigMap match the user/group ownership on the NAS share. LinuxServer.io containers use these environment variables to set the runtime user.

```bash
kubectl get configmap -n media media-env -o yaml
```

### A PVC Stays `Terminating`

A PVC is not released while any pod still references it, including pods that have already completed. The `config-backup-*` CronJobs mount each app's config volume, so a `Completed` backup pod holds the claim long after the job finished. Scaling the application to zero is not enough.

```bash
kubectl get pods -n <ns> -o json | jq -r \
  '.items[] | select(.spec.volumes[]?.persistentVolumeClaim.claimName=="<pvc>") | .metadata.name'
```

Delete every pod that listing returns, then the `pvc-protection` finalizer clears on its own.

## Network Issues

### Service Unreachable

An application's service does not respond.

```bash
kubectl get svc -n <namespace>
kubectl get endpoints -n <namespace> <service-name>
```

If endpoints are empty, the service selector does not match any running pods.

### Ingress Not Working

The application is running but not reachable via its hostname.

**Diagnosis:**

```bash
# Check HTTPRoute resources
kubectl get httproute -n <namespace>

# Check Gateway status
kubectl get gateway homelab-gateway -n default

# Verify DNS resolves to the Cilium L2 VIP
dig <app-name>.home.seneker.io
```

**Common causes:**

- DNS does not point to the Gateway's L2 LoadBalancer address
- HTTPRoute parentRef does not reference the correct Gateway
- The backend service name or port is misconfigured
- The app's network policy does not allow ingress from the gateway (`fromEntities: [ingress]`)

### VPN Not Connecting

The Gluetun VPN container fails to establish a connection, blocking qBittorrent.

```bash
kubectl logs -n media -l app.kubernetes.io/instance=downloads -c gluetun
```

**Common causes:**

- VPN credentials secret is missing or contains incorrect values
- VPN provider is experiencing an outage
- Firewall rules blocking the VPN connection

## Certificate Issues

### TLS Errors in Browser

The browser reports a certificate error for a `home.seneker.io` name. The Gateway serves `home-gateway-tls`, a publicly trusted Let's Encrypt certificate, so any warning means the certificate is missing, expired or does not cover the name.

**Diagnosis:**

```bash
# Check the gateway certificate
kubectl describe certificate home-gateway-tls -n default

# Check the ClusterIssuer
kubectl describe clusterissuer letsencrypt-production

# Check pending DNS-01 challenges, then describe a stuck one
kubectl get challenges -A
kubectl describe challenge <name> -n default

# Check cert-manager logs
kubectl logs -n cert-manager -l app.kubernetes.io/name=cert-manager
```

**Common causes:**

- The `letsencrypt-production` ClusterIssuer is not ready, for example because its ACME account is not registered
- A DNS-01 challenge is stuck because `route53-dns01-credentials` is missing or not synced from Vault, or because Route 53 rejects the change to the `_acme-challenge.home.seneker.io` TXT record
- The challenge record has not propagated to the public resolvers cert-manager checks (`1.1.1.1`, `9.9.9.9`)
- cert-manager pods are not running
- The hostname is not `home.seneker.io` or a direct subdomain of it, which the certificate does not cover

!!! note
    Test issuer or certificate changes against `letsencrypt-staging` first; its certificates are not browser-trusted, but it avoids Let's Encrypt production rate limits.

## Vault Issues

### Vault Pod Fails to Start (`CreateContainerConfigError`)

The `vault-aws-kms` Secret is missing from the `vault` namespace. Vault needs it to decrypt its root key through AWS KMS before it can start, and it cannot come from Vault. Create it from the protected env file, as step 4 of the [complete cluster rebuild](disaster-recovery.md#complete-cluster-rebuild) shows.

### Vault Starts but Remains Sealed

Vault is running but KMS connectivity is failing. Check the logs:

```bash
kubectl -n vault logs vault-0
```

Look for `failed to unseal` or `AccessDeniedException`. Verify the IAM policy attached to the Vault user allows `kms:Decrypt`, `kms:Encrypt`, and `kms:DescribeKey` on the key, and that the credentials in `vault-aws-kms` are correct.

### ESO Shows `SecretSyncError`

Vault is unsealed but ExternalSecrets fail to sync. Read the condition message with `kubectl describe externalsecret -n <namespace> <name>`. A missing path or property means the Vault data does not match the manifest. An authentication error means ESO's Kubernetes auth role or policy in Vault needs fixing. After fixing the cause, force a resync:

```bash
kubectl annotate externalsecret <name> -n <namespace> \
  force-sync=$(date +%s) --overwrite
```
