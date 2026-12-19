# ADR-014: Kyverno for Policy Enforcement

## Status

Accepted

## Context

The cluster needs guardrails to enforce security and operational standards across all workloads: image tag hygiene, resource limits, non-root execution, read-only filesystems, and standard labeling. These should be enforced or audited consistently without relying on manual review of every manifest.

## Decision

Use Kyverno as the Kubernetes policy engine, with policies written as CEL-based `ValidatingPolicy` resources. The five workload policies (image tags, labels, read-only root filesystems, resource limits and non-root execution) deny non-compliant pods at admission. Namespaces with workloads that cannot conform (linuxserver root images, Velero dynamic jobs, GPU operators) are excluded per-policy rather than left in audit mode.

Kyverno also enforces the Pod Security baseline: privileged containers, host namespaces and ports, `hostPath`, added capabilities, unsafe sysctls, and disabled seccomp, AppArmor or SELinux confinement. These controls exclude only `kube-system`. A workload that needs one of them gets a per-workload `PolicyException` listing exactly the values it may use; exceptions are honored only in the `kyverno` namespace. A workload whose host paths differ per pod, such as Velero's hosting pods under `/var/lib/kubelet/pods/`, may instead be allowed the paths below one directory with a `prefix:` value.

Other decisions add their own policies on the same engine, such as the Multus guards ([ADR-028](028-multus-iot-attachments.md)) and the restore-test fences ([ADR-034](034-restore-testing.md)).

## Alternatives Considered

- **OPA / Gatekeeper**: The original Kubernetes policy engine. Policies are written in Rego, a purpose-built query language. Powerful, but Rego is unfamiliar to most Kubernetes operators and harder to review in pull requests.
- **Kubewarden**: Policies as WebAssembly modules. Interesting technology but smaller ecosystem and community compared to Kyverno. Fewer pre-built policies available.
- **Pod Security Standards (PSS) only**: Built into Kubernetes via namespace labels. Limited to three fixed profiles (privileged, baseline, restricted) with no custom rules. Cannot enforce image tag policies, label requirements, or resource limits.
- **No policy engine**: Rely on code review and convention. One missed `:latest` tag or missing resource limit can cause production issues.

## Rationale

- **Kubernetes-native policies**: Kyverno policies are Kubernetes resources with CEL expressions, not a separate language. They are readable by anyone familiar with Kubernetes and reviewable in the same PR workflow as application manifests.
- **Full enforcement with targeted exclusions**: All policies enforce at admission. Workloads that cannot conform (linuxserver root images, Velero dynamic jobs, GPU device plugins) are excluded by namespace rather than leaving policies in audit mode cluster-wide.
- **Namespace exclusions**: System namespaces (kube-system, kyverno, argocd, cilium-test) are excluded from all workload policies. Namespaces with legitimate non-compliance (media, auth, backups, monitoring, nfs-provisioner, local-path-storage, proxmox-csi, intel-gpu-operator, restore-sandbox) are excluded only from the specific policies they cannot satisfy.
- **Per-workload exceptions for host access**: A namespace exclusion would let every workload in `media`, `backups` or `monitoring` run privileged because one of them needs a host path or capability. Exceptions with allowed values keep the policy evaluating the exempted workload, so Jellyfin may mount `/dev/dri` and nothing else. Keeping exceptions in the `kyverno` namespace means a namespace's own users cannot exempt themselves.
- **Background scanning**: All policies run background evaluation, scanning existing resources on a schedule as well as at admission time. This catches drift and pre-existing violations.

## Consequences

- Kyverno's admission webhook adds latency to every pod creation and fails closed, so the admission controller runs three replicas, Kyverno's HA minimum, to keep one serving through every drain.
- Namespace exclusion lists must be maintained as new infrastructure namespaces are added. A missed exclusion could block critical system pods.
- A workload that needs host access cannot deploy until its exception exists. Exceptions match a namespace and a label, so any pod with that label in that namespace receives the exception's values.
- An operator can create pods its own manifests never show, such as the per-volume hosting pods Velero's node-agent creates for file system backups. An exception and its test must cover those pods too, or the operator's work fails at admission.
- Excluded namespaces should be revisited periodically. If upstream images add non-root support or workloads gain resource limits, exclusions can be removed to tighten coverage.
