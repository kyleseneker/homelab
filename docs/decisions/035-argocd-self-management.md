# ADR-035: Argo CD Manages Itself

## Status

Accepted

## Context

Argo CD reconciles every component under `k8s/clusters/` from Git ([ADR-004](004-argocd-applicationset.md)). Its own installation and the ApplicationSet that generates those Applications live in `k8s/bootstrap/`, outside that loop. Without something to reconcile them, a merged Renovate bump to the Argo CD install manifest never deploys, and neither does a change to Argo CD's SSO, RBAC or notification settings. Manual edits to those settings would also stay in place, since nothing compares them with Git.

Argo CD documents [managing itself](https://argo-cd.readthedocs.io/en/stable/operator-manual/declarative-setup/#manage-argo-cd-using-argo-cd) as the way to run it declaratively. Flux does the same by default through `flux bootstrap`.

## Decision

Two Applications in `k8s/bootstrap/applicationsets/` put Argo CD's own configuration under GitOps:

- `argocd` syncs `k8s/bootstrap/argocd`, the pinned upstream install with the homelab's patches and route.
- `cluster-apps` syncs `k8s/bootstrap/applicationsets`, which holds the ApplicationSet and both Applications, itself included.

Both use automated sync with prune, self-heal, retry and server-side apply, the same policy as the generated Applications. On a new cluster, `make k8s-bootstrap` installs Argo CD and applies the two Applications. From then on a merge to `main` deploys every change, Argo CD upgrades included.

Neither Application has the resources finalizer, so deleting one leaves what it manages in place. The Argo CD CRDs, the `argocd` Namespace and the ApplicationSet carry `argocd.argoproj.io/sync-options: Delete=false,Prune=false`, so a cascading delete or a render that drops them cannot remove them. Removing the CRDs would delete every Application, and removing the ApplicationSet would delete every generated Application with its resources.

The restore lab keeps its manual bootstrap. Its overlay drops both Applications, because `make lab-argocd` installs a different Argo CD configuration and the lab's restore tooling expects every lab Application to belong to the `restore-lab` project.

## Alternatives Considered

- **Manual bootstrap with drift detection**: `make k8s-bootstrap` applies every change, a drift script compares Git with the cluster, and an alert fires when the running version differs from the pin. Every Argo CD upgrade and setting change needs a person to notice and apply it.
- **Terraform or Ansible with a Helm provider**: Moves Argo CD into the infrastructure pipeline. An upgrade becomes a `terraform apply` or a playbook run instead of a `kubectl apply`, which is still a manual step outside GitOps, and the install would move from the upstream manifest to the Helm chart.
- **Argo CD Autopilot**: Generates a self-managing repository layout and adds a CLI to maintain it. It would replace the existing ApplicationSet layout, and it is an argoproj-labs project rather than part of Argo CD.
- **A management cluster**: A separate Argo CD manages this cluster, as in hub-and-spoke fleets. It needs a second permanent cluster, and that cluster's Argo CD would still need managing.

## Rationale

- **Upgrades are ordinary changes**: A Renovate bump to the install manifest deploys on merge and posts the same Slack notifications as any other sync.
- **Settings stay in Git**: Self-heal reverts manual edits to Argo CD's ConfigMaps, RBAC and route, as it does for every other component.
- **Drift shows in Argo CD**: The two Applications go OutOfSync like any other, which replaces the version alert and the drift script.
- **Recovery stays the same**: `make k8s-bootstrap` still installs Argo CD from Git, now on a new cluster or after a failure.

## Consequences

- A bad change to `k8s/bootstrap/argocd` can break the controller that would sync the fix. Recovery is `make k8s-bootstrap` from a fixed commit.
- Argo CD upgrades still step one minor version at a time. When Renovate proposes a jump across several minors, the pin moves through each one in turn.
- During its own upgrade the application controller restarts mid-sync, and the new controller finishes the operation.
- A non-cascading delete of the `argocd` Application leaves Argo CD running but unmanaged. A cascading delete removes the controllers but keeps the CRDs, the namespace and every Application. `make k8s-bootstrap` recovers from either.
- `k8s/bootstrap/argocd` must keep applying on a cluster without External Secrets, because Argo CD installs External Secrets.
- An ExternalSecret that merges keys into a Secret from the install, such as `argocd-secret`, needs a `target.template`. Without one, External Secrets copies the ExternalSecret's own Argo CD tracking annotation onto the Secret at every refresh, and the `argocd` Application re-syncs it each time.
