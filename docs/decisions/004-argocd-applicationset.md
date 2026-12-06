# ADR-004: Argo CD ApplicationSet with Git File Generator

## Status

Accepted

## Context

The cluster needs a GitOps controller to reconcile the desired state in Git with the live cluster state. The controller must handle Helm charts, plain YAML manifests, and independent deployment of components with diverse configurations.

## Decision

Use an Argo CD ApplicationSet with a Git File Generator that discovers `config.yml` files and generates independent Applications per component. Each app has:

- **`config.yml`**: App metadata (name, namespace, chart info, sync options)
- **`values.yml`**: Helm values
- **`kustomization.yml`**: Lists supporting resources like PDBs, HTTPRoutes, and other CRs (only for apps that have them)

Helm apps use multi-source Applications: the chart source, a git ref for values, and optionally a kustomize source for supporting resources. Git-directory apps, such as `network-policies` and `gateway`, use a single git source.

A single ApplicationSet definition (`k8s/bootstrap/applicationsets/cluster-apps.yml`) uses `templatePatch` with Go template conditionals to handle both Helm and git source types.

## Alternatives Considered

- **App-of-apps with directory recursion**: A root Application manages child Application manifests. Parent health and sync configuration can order child creation, while each child retains its own reconciliation. This adds a parent Application and explicit child manifests where the Git File Generator can discover components directly.
- **Flux v2**: Comparable GitOps controller with HelmRelease and Kustomization CRDs. Uses a reconciliation-loop model rather than Argo CD's sync model. No built-in UI.
- **Two separate ApplicationSets** (one for Helm, one for git): Avoids `templatePatch` conditionals but duplicates the template definition.

## Rationale

- **Independent syncs**: Each Application syncs in isolation. A broken app does not block fixes to other apps.
- **Per-app control**: Each `config.yml` carries distinct sync options, namespace targeting, and chart versions.
- **Discoverability**: Adding a new app means creating a directory with `config.yml` + `values.yml`. The ApplicationSet generator picks it up automatically, with no generator template to update.
- **Multi-source**: Helm values live in git (`values.yml`) rather than inline in the Application spec. Supporting resources (PDBs, HTTPRoutes, and other CRs) are applied alongside the chart via a kustomize source, keeping everything in one Application.
- **Self-heal + prune**: Automated sync with `selfHeal: true` and `prune: true` ensures Git remains the single source of truth.
- **UI**: Argo CD's web UI provides at-a-glance health status and sync state per app, which is valuable for quick visibility.

## Namespace Strategy

- **Single-app namespaces**: `CreateNamespace=true` on the Application. No separate namespace manifest.
- **Shared namespace (media)**: A dedicated `media/prereqs` Application owns the namespace, shared PV, and shared ConfigMap. Apps in it are named after the app alone; resources the whole namespace shares take a `media-` prefix.

## Consequences

- `templatePatch` is required for conditional `sources` vs `source` rendering. If Argo CD changes templatePatch behavior, the ApplicationSet definition may need updating.
- Supporting resources applied via kustomize must include CRD-defaulted fields explicitly (e.g., `conversionStrategy`, `decodingStrategy`, `weight` on HTTPRoute backendRefs) because server-side diff does not always account for these in multi-source apps.
- The ApplicationSet sits outside its own generator. `make k8s-bootstrap` applies it on a new cluster, and from then on the `cluster-apps` Application keeps it in sync ([ADR-035](035-argocd-self-management.md)).
