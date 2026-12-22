# Adding a New Application

Every app is an Argo CD Application that the `cluster-apps` ApplicationSet generates from a `config.yml` file. Its Git file generator matches `k8s/clusters/homelabk8s01/**/config.yml`, so a new directory with a `config.yml` deploys on the next push. A Helm app also has `values.yml`, and optionally a `kustomization.yml` listing supporting resources. [GitOps](../architecture/gitops.md) explains the pattern.

## Step 1: Create the Application Directory

- **Media apps**: `k8s/clusters/homelabk8s01/apps/media/<app-name>/`
- **Other apps**: `k8s/clusters/homelabk8s01/apps/<app-name>/`
- **Infrastructure components**: `k8s/clusters/homelabk8s01/infrastructure/<name>/`

```bash
mkdir -p k8s/clusters/homelabk8s01/apps/media/<app-name>
```

## Step 2: Create config.yml

The file must be named `config.yml`. The generator never discovers a `config.yaml`.

```yaml
appName: <app-name>
namespace: media
sourceType: helm
chartRepo: https://bjw-s-labs.github.io/helm-charts
chartName: app-template
chartVersion: <version>
createNamespace: false
hasResources: true
syncOptions:
  - ServerSideApply=true
  - ServerSideDiff=true
```

Use the same app-template version as the other apps, so Renovate updates them together.

### Fields

| Field | Description |
|-------|-------------|
| `appName` | Application name, unique across every `config.yml` |
| `namespace` | Target namespace. Required for Helm. A `git` source whose manifests set their own namespaces can use `''` |
| `sourceType` | `helm` for a chart, or `git` for a directory of manifests |
| `chartRepo`, `chartName`, `chartVersion` | Helm only. `chartRepo` is an HTTPS repository, or an OCI registry path without `oci://` such as `ghcr.io/recyclarr/charts` |
| `hasResources` | Helm only. `true` when the directory has a `kustomization.yml`, which Argo adds as a third source |
| `gitPath` | `git` only. The directory Argo builds, with or without a `kustomization.yml` |
| `createNamespace` | `true` adds `CreateNamespace=true`. `media` belongs to the `media-prereqs` Application, so media apps use `false` |
| `syncOptions` | Argo CD sync options. Most apps use `ServerSideApply=true` and `ServerSideDiff=true` |
| `annotations` | Optional annotations on the generated Application |

The ApplicationSet renders with `missingkey=error`, so every field except `annotations` must be present for its source type, or the generator stops. `createNamespace` and `hasResources` are YAML booleans, never quoted strings. Keep `chartRepo`, `chartName` and `chartVersion` on consecutive lines in that order, because Renovate's regex reads them that way. Quote a version YAML would read as a number, such as `"1.16"`.

## Step 3: Create values.yml

This template is for an app-template media app whose image runs as a non-root user:

```yaml
defaultPodOptions:
  securityContext:
    runAsUser: 977
    runAsGroup: 988
    fsGroup: 988
    runAsNonRoot: true

controllers:
  main:
    containers:
      main:
        image:
          repository: <image-repository>
          tag: <image-tag>
        envFrom:
          - configMapRef:
              name: media-env
        securityContext:
          allowPrivilegeEscalation: false
          readOnlyRootFilesystem: true
          capabilities:
            drop:
              - ALL
        resources:
          requests:
            cpu: 100m
            memory: 256Mi
          limits:
            cpu: 500m
            memory: 512Mi
        probes:
          liveness:
            enabled: true
          readiness:
            enabled: true
          startup:
            enabled: true

service:
  main:
    controller: main
    ports:
      http:
        port: <port>

route:
  main:
    enabled: true
    kind: HTTPRoute
    parentRefs:
      - group: gateway.networking.k8s.io
        kind: Gateway
        name: homelab-gateway
        namespace: default
        sectionName: https-home
    hostnames:
      - <app-name>.home.seneker.io
    rules:
      - matches:
          - path:
              type: PathPrefix
              value: /
        backendRefs:
          - name: <app-name>
            port: <port>

persistence:
  tmp:
    type: emptyDir
    globalMounts:
      - path: /tmp
  config:
    type: persistentVolumeClaim
    storageClass: nfs-client
    accessMode: ReadWriteOnce
    size: 1Gi
    globalMounts:
      - path: /config
  data:
    type: persistentVolumeClaim
    existingClaim: media-data
    globalMounts:
      - path: /data/media
        subPath: media
        readOnly: true
```

Replace the `<placeholder>` values with your application's specifics. Mount only the part of `media-data` the app uses, read-only unless it writes there. An app that hardlinks or moves files between downloads and the library needs the whole volume at `/data` ([Storage](../architecture/storage.md#path-mapping-by-application)). The user and group match `PUID` and `PGID` in the `media-env` ConfigMap, which own the shared media volume.

The hostname needs no DNS record. The UniFi wildcard record `*.home.seneker.io` already resolves it to the Gateway ([DNS](../architecture/network-infrastructure.md#dns)). To put the app behind Authentik, follow [Adding an App to SSO](adding-app-to-sso.md).

An app that keeps a SQLite database needs its config on `proxmox-lvm` instead, through a standalone PVC referenced by `existingClaim`, because SQLite cannot lock over NFS. A new volume's root belongs to root, so an app that drops to `PUID` also sets the pod's `fsGroup` to `PGID`. Velero skips `proxmox-lvm` volumes, so also add the app to [Config Backup](../apps/config-backup.md). [Storage](../architecture/storage.md) explains both.

!!! tip
    Use an existing app's `values.yml` as a starting point. The Sonarr values at `k8s/clusters/homelabk8s01/apps/media/sonarr/values.yml` are a good reference for a typical media application.

!!! note "linuxserver.io images"
    linuxserver.io images start as root and switch to `PUID` and `PGID` through the s6-overlay init system. Drop the pod `securityContext`, remove `readOnlyRootFilesystem: true` and add the `SETUID`, `SETGID` and `CHOWN` capabilities, as Sonarr does. Only namespaces that the root and read-only [Kyverno policies](../infrastructure/kyverno.md) exclude, such as `media`, accept them.

## Step 4: Add Secrets (If Needed)

If the application needs secrets such as API keys or credentials:

1. Create an ExternalSecret manifest in the app directory named `<app-name>-external-secret.yml`. Git ignores any other `*-secret.yml` file.

    ```yaml
    apiVersion: external-secrets.io/v1
    kind: ExternalSecret
    metadata:
      name: <app-name>-secrets
      namespace: media
    spec:
      refreshInterval: 1h
      secretStoreRef:
        kind: ClusterSecretStore
        name: vault-backend
      target:
        name: <app-name>-secrets
      data:
        - secretKey: API_KEY
          remoteRef:
            key: apps/<app-name>
            property: API_KEY
            conversionStrategy: Default
            decodingStrategy: None
            metadataPolicy: None
    ```

2. List it in the app's `kustomization.yml` and set `hasResources: true` in `config.yml`:

    ```yaml
    apiVersion: kustomize.config.k8s.io/v1beta1
    kind: Kustomization
    resources:
      - <app-name>-external-secret.yml
    ```

3. With `VAULT_TOKEN` exported, write the value to Vault. The helper prompts for it without echoing and keeps the path's other keys:

    ```bash
    make vault-put-secret SECRET_PATH=apps/<app-name> KEY=API_KEY
    ```

4. Reference the secret in `values.yml` through `envFrom` or `env.valueFrom`, and add the path to the [Vault path table](../architecture/secrets.md#vault-path-structure).

## Step 5: Allow Its Traffic

Every pod starts in default deny, with only cluster DNS allowed. Add a `networkpolicy.yml` beside the app's values with what it needs: ingress from the gateway (`fromEntities: [ingress]`) if it has its own route, the ports other apps call, the Kubernetes API, and addresses outside the cluster. List it in `kustomization.yml` and set `hasResources: true`. Select the app's pods by label, and refer to outside addresses by their `CiliumCIDRGroup`. `infrastructure/network-policies/<namespace>.yml` holds only rules shared by several apps in one namespace, such as same-namespace traffic in `media` ([Network Policies](../infrastructure/network-policies.md)).

## Step 6: Run the Checks

Run the checks CI runs before pushing:

```bash
make k8s-render
python3 -m unittest discover -s tests
yamllint -c .yamllint.yml k8s/
```

- `make k8s-render` checks every `config.yml` against the ApplicationSet contract with `scripts/check-appset-contract.py`, renders each chart and kustomization, and validates the results against schemas from the pinned CRDs. It also fails on a file in a kustomization directory that the `kustomization.yml` does not list, apart from `config.yml` and `values.yml`. It needs `helm`, `kustomize` and `kubeconform`. `./scripts/render-manifests.sh --contract-only` runs only the contract check.
- `tests/test_repository_tools.py` checks that Renovate finds each chart exactly once with the right version.
- `tests/test_drill_fence.py` fails when the chart repository's host is missing from `pve_drill_fence_proxy_hosts` in `ansible/roles/pve_drill_fence/defaults/main.yml`. An image from a registry the fence has no cache for cannot pull in a drill either, so add a cache to `pve_drill_fence_registries` too ([Drill Fence](../infrastructure/drill-fence.md)).
- CI also runs Trivy against `k8s/` and fails on CRITICAL or HIGH misconfigurations. Accepted findings go in `.trivyignore.yaml`.

Kyverno enforces its policies at admission, so a violation shows up as a failed sync with the policy's message. In a new namespace, containers need CPU and memory limits, the `app.kubernetes.io/name` label, an image tag other than `latest`, `runAsNonRoot` and a read-only root filesystem. Some existing namespaces, `media` among them, are excluded from the last two. [Kyverno](../infrastructure/kyverno.md) lists each policy's exclusions.

## Step 7: Commit and Push

Confirm `git status` lists every new file, then commit and push:

```bash
git add k8s/clusters/homelabk8s01/apps/media/<app-name>/
git commit -m "feat(media): add <app-name>"
git push
```

The ApplicationSet discovers the new `config.yml` and generates the Application. Watch it in the Argo CD UI at `https://argocd.home.seneker.io`.

## Verification

1. Check that Argo CD picked up the new application:

    ```bash
    kubectl get application -n argocd <app-name>
    ```

2. Verify the pod is running:

    ```bash
    kubectl get pods -n media -l app.kubernetes.io/instance=<app-name>
    ```

3. Open the web UI at `https://<app-name>.home.seneker.io` and confirm it loads.
