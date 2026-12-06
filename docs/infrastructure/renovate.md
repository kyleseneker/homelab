# Renovate

Renovate runs as the installed GitHub App and opens dependency update PRs before 9am on Saturdays. Its configuration is `renovate.json`. It does not deploy bootstrap resources or upgrade Kubernetes nodes.

## Discovery

| Dependency | Mechanism |
|---|---|
| HTTP Helm charts | Custom regex reads `chartRepo`, `chartName` and `chartVersion` in ApplicationSet `config.yml` files |
| OCI Helm charts (Arrchitect) | Custom regex maps a `ghcr.io` chart to the Docker datasource with semantic versions, tracked by version instead of digest |
| Application images | Custom regex reads app-template `repository`/`tag` pairs and inline `image:` and image volume `reference:` values |
| Argo CD install manifest | Custom regex reads the pinned raw GitHub manifest URL in `k8s/bootstrap` and `k8s/components` |
| KMS plugin image | Custom regex reads `k8s_control_plane_kms_plugin_image` in the control-plane role's defaults ([ADR-036](../decisions/036-etcd-secret-encryption.md)) |
| GitHub Actions and Terraform | Built-in managers |

The built-in Argo CD manager cannot read these metadata files, so the custom chart managers cover them. `tests/test_repository_tools.py` checks that each Helm `config.yml` is extracted exactly once, with its unquoted chart version.

Related packages are grouped: app-template charts, linuxserver image minors and patches, the monitoring charts, Velero with its AWS plugin, VPA with Goldilocks, the Intel GPU charts, and Authentik with its LDAP outpost image. Digest pinning is on, so check a reference itself before assuming it carries a digest.

Some packages are held or excluded:

- `registry.k8s.io/etcd` follows kubeadm's etcd version, so Renovate leaves it alone. Update it with the [Kubernetes upgrade procedure](../runbooks/upgrading-kubernetes.md).
- Postgres stays on major 17 until an Authentik upgrade moves it ([Authentik](authentik.md#upgrades)).
- The descheduler and VPA charts have version caps tied to the Kubernetes minor ([Descheduler](descheduler.md#versioning), [VPA](vpa.md#version-hold)).
- Kyverno chart 3.10.0 is skipped ([Kyverno](kyverno.md#pod-security-baseline)).
- kube-prometheus-stack and Loki get one PR per major, so migrations are taken in order.

## Review and Verification

Run `make k8s-render` and the relevant regression checks before merging. Read upstream migration and compatibility notes for platform changes. After a change to `renovate.json`, check the next dependency dashboard and the PRs it opens, because local regex tests do not exercise the hosted service.

Argo CD updates deploy on merge, because the `argocd` Application syncs the new install manifest ([ADR-035](../decisions/035-argocd-self-management.md)). Take them one minor version at a time. Check each application after it deploys, since a merged version PR does not prove application behavior, backup compatibility or recovery.

See [ADR-012](../decisions/012-renovate-dependency-management.md) and [Renovate custom regex managers](https://docs.renovatebot.com/modules/manager/regex/).
