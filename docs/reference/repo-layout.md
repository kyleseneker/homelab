# Repository Layout

Annotated directory tree showing the purpose of each section of the repository.

```
homelab/
├── Makefile                         # All operational commands
├── mkdocs.yml                       # Documentation site config
├── docs-requirements.txt            # MkDocs dependencies
├── renovate.json                    # Renovate dependency update config
├── docs/                            # Documentation source
├── .lab/                            # Ignored lab key, kubeconfig and tunnel socket
├── scripts/
│   ├── restore-lab-access.sh         # Isolated lab SSH and API access
│   ├── bootstrap-restore-lab.py      # Guarded lab ArgoCD bootstrap
│   ├── restore-lab-data.py           # Private lab rebuild inputs
│   ├── vault-init.sh                # One-time Vault init + ESO K8s auth setup
│   ├── render-manifests.sh          # Render every ApplicationSet manifest offline
│   ├── check-alert-metrics.sh       # Verify alert selectors match live Prometheus series
│   └── gen-crd-schemas.sh           # Generate kubeconform schemas from Arrchitect, Gateway API and Cilium CRDs
├── packer/
│   └── k8s-node/                    # K8s node VM template
│       ├── k8s-node.pkr.hcl         # Packer build config (proxmox-iso)
│       ├── variables.pkr.hcl        # Variable definitions
│       ├── k8s-node.auto.pkrvars.hcl.example  # Example variables
│       ├── playbook.yml             # Ansible provisioner playbook
│       └── http/                    # Ubuntu autoinstall config
│           ├── user-data
│           └── meta-data
├── terraform/
│   ├── modules/proxmox-vm/          # Reusable VM module
│   ├── hosts/<cluster>/             # Per-cluster VM provisioning
│   │   ├── terraform.tfvars.example # Example variables
│   │   ├── variables.tf             # Variable definitions
│   │   ├── main.tf                  # VM provisioning
│   │   ├── providers.tf             # Provider config
│   │   ├── versions.tf              # Version constraints
│   │   └── outputs.tf               # Terraform outputs
│   └── aws/                         # KMS key for Vault unseal, IAM user for offsite backup
├── ansible/
│   ├── ansible.cfg                  # Ansible configuration
│   ├── requirements.yml             # Galaxy collections
│   ├── playbooks/
│   │   ├── group_vars -> ../group_vars # Load shared vars for playbooks
│   │   ├── pve-host.yml             # Proxmox host setup
│   │   ├── k8s-cluster.yml          # Production K8s bootstrap
│   │   ├── k8s-control-plane.yml    # Control-plane settings only (API server, audit, KMS plugin)
│   │   ├── k8s-upgrade.yml          # One Kubernetes minor upgrade, node by node
│   │   ├── containerd-upgrade.yml   # Rolling containerd upgrade
│   │   ├── drill-fence.yml          # Drill fence on the Proxmox host
│   │   ├── drill-node.yml           # Fit drill machines to the fence
│   │   ├── restore-lab-host.yml     # Drill provisioning identity
│   │   ├── restore-lab-prepare.yml  # Lab prerequisites without initializing Kubernetes
│   │   └── restore-lab.yml          # Isolated K8s bootstrap without NFS
│   ├── inventory/
│   │   ├── <pve-host>/              # Proxmox host inventory + vaulted vars
│   │   ├── drill/                   # Recovery drill machines
│   │   └── <cluster>/               # K8s node inventory + cluster vars
│   ├── roles/
│   │   ├── base/                    # Common node setup
│   │   ├── igpu/                    # Intel iGPU driver setup
│   │   ├── nfs/                     # NFS client setup
│   │   ├── k8s_prereqs/             # Container runtime, kubeadm
│   │   ├── k8s_control_plane/       # kubeadm init, API server settings, KMS plugin, Cilium
│   │   ├── k8s_worker/              # kubeadm join
│   │   ├── pve_repos/               # Proxmox repo config
│   │   ├── pve_unattended_upgrades/ # Daily Debian security updates only
│   │   ├── pve_patch_window/        # Monthly full upgrade and reboot
│   │   ├── pve_api_token/           # Proxmox API token
│   │   ├── pve_cloud_init/          # Cloud-init template
│   │   ├── pve_iommu/               # IOMMU/VFIO setup
│   │   ├── pve_pci_mapping/         # PCI device mapping
│   │   ├── pve_network/             # Bridges and VLAN subinterfaces
│   │   ├── pve_serial_console/      # Host console on AMT Serial-over-LAN
│   │   ├── pve_isolate_cpus/        # Keep faulty CPUs out of scheduling (isolcpus)
│   │   ├── pve_cpufreq/             # CPU governor, energy preference and frequency cap
│   │   ├── pve_guests_retry/        # Retry guest autostart when it fails
│   │   ├── pve_coredump/            # Keep crash dumps (systemd-coredump)
│   │   ├── node_unattended_upgrades/ # Daily Ubuntu security and regular updates on nodes
│   │   ├── node_apt_metrics/        # Pending-update metrics for node-exporter
│   │   ├── drill_node/              # Fit drill machines to the drill fence
│   │   ├── pve_drill_fence/         # Drill bridge, its firewall, forward proxy, registry caches and time
│   │   ├── pve_restore_lab/         # Drill provisioning identity and template check
│   │   ├── pve_ups/                 # NUT server for the CyberPower UPS
│   │   ├── pve_node_exporter/       # Host node-exporter and NVMe collector
│   │   ├── pve_disable_ksm/         # Disable KSM (ksmd oops wedges guests)
│   │   ├── pve_disable_wireless/    # Disable the unused AX211 radio
│   │   └── tfc_agent/               # Terraform Cloud agent
│   └── group_vars/all/
│       └── vars.yml                 # Global variables
├── k8s/
│   ├── bootstrap/                   # Applied with kubectl, NOT reconciled by ArgoCD
│   │   ├── argocd/                  # ArgoCD installation
│   │   │   ├── kustomization.yml    # Kustomize overlay
│   │   │   └── ingress.yml          # ArgoCD HTTPRoute
│   │   ├── restore-lab/             # Lab ArgoCD and ApplicationSet overlays
│   │   └── applicationsets/         # ApplicationSet definitions
│   │       ├── kustomization.yml    # Kustomize wrapper
│   │       └── cluster-apps.yml     # Git File Generator ApplicationSet
│   ├── components/
│   │   ├── argocd/                  # Shared pinned ArgoCD installation
│   │   ├── gateway-api/             # Gateway API CRDs
│   │   └── kyverno-policies/        # Shared ValidatingPolicy manifests
│   └── clusters/<cluster>/
│       ├── infrastructure/          # Platform components
│       │   ├── vault/
│       │   │   ├── config.yml       # App metadata for ApplicationSet
│       │   │   ├── values.yml       # Helm values
│       │   │   ├── kustomization.yml # Supporting resources list
│       │   │   ├── pdb.yml          # Supporting resource
│       │   │   └── httproute.yml    # Supporting resource
│       │   ├── external-secrets/
│       │   ├── cert-manager/
│       │   ├── gateway/             # Gateway + L2 pool + HTTP redirect
│       │   ├── gateway-api/         # Gateway API CRD installation
│       │   ├── metrics-server/
│       │   ├── nfs-provisioner/
│       │   ├── local-path-provisioner/
│       │   ├── intel-gpu-operator/
│       │   ├── intel-gpu-plugin/
│       │   ├── kube-prometheus-stack/
│       │   ├── loki/
│       │   ├── alloy/
│       │   ├── nut-exporter/
│       │   ├── snmp-exporter/       # UNAS Pro SNMPv3 metrics
│       │   ├── garage/
│       │   ├── velero/
│       │   ├── etcd-backup/
│       │   ├── authentik/
│       │   ├── reloader/
│       │   ├── descheduler/
│       │   ├── vpa/
│       │   ├── goldilocks/
│       │   ├── kyverno/
│       │   ├── kyverno-policies/
│       │   └── network-policies/    # Cluster baseline, shared namespace rules, admin denies
│       └── apps/                    # User-facing applications
│           ├── homepage/
│           ├── uptime-kuma/
│           ├── arrchitect/          # Media app configuration operator
│           └── media/
│               ├── prereqs/         # Shared namespace, PV, ConfigMap, API keys
│               ├── media-config/    # Arrchitect custom resources
│               ├── config-backup/   # Nightly SQLite dumps to NFS
│               ├── jellyfin/
│               ├── sonarr/
│               ├── radarr/
│               ├── prowlarr/
│               ├── bazarr/
│               ├── seerr/
│               ├── downloads/
│               ├── recyclarr/
│               ├── tdarr/
│               ├── unpackerr/
│               ├── flaresolverr/
│               └── exportarr/
├── .github/workflows/
│   ├── validate.yml                 # Lint, kubeconform, secret scan, manifest render
│   └── docs.yml                     # Build and publish the MkDocs site
├── .pre-commit-config.yaml          # Pre-commit hooks
├── .yamllint.yml                    # YAML lint rules
├── .ansible-lint                    # Ansible lint rules
├── .editorconfig                    # Editor settings
├── .gitignore                       # Git ignore rules
├── .trivyignore                     # Trivy false positive suppressions
├── CONTRIBUTING.md                  # Contribution guide
└── README.md                        # Project overview
```

## Design Decisions

**ApplicationSet with Git File Generator.** A single ApplicationSet discovers `config.yml` files via the glob `k8s/clusters/homelabk8s01/**/config.yml` and generates an Application per component. Each app has its own `config.yml` (metadata), `values.yml` (Helm values), and optionally a `kustomization.yml` (supporting resources). This gives full per-app control over chart versions, sync options, and namespace targeting while allowing independent syncs -- a broken app never blocks fixes to other apps.

The file extension is load-bearing: the generator matches `config.yml`, not `config.yaml`. A file named with the other extension is silently ignored.

**Three source types.** `config.yml` sets `sourceType` to one of:

| `sourceType` | Produces | Used by |
|--------------|----------|---------|
| `helm` | Multi-source Application: chart repo + `values.yml` from git + optional kustomize dir | Most components |
| `git` | Single-source Application pointing at `gitPath` | Plain manifests: gateway, network policies, etcd-backup, media-prereqs |
| `kustomize` | Single-source Application over a kustomize directory | local-path-provisioner |

**Separation of infrastructure and apps.** Infrastructure components (Vault, External Secrets, cert-manager, Cilium Gateway, storage provisioners, monitoring) are the dependencies user-facing applications rest on. Nothing enforces the ordering -- see [Deployment Ordering](../infrastructure/index.md#deployment-ordering) -- but the split keeps the dependency direction legible.

**Namespace strategy.** Single-app namespaces use `CreateNamespace=true` on the Application, requiring no separate namespace manifest. The shared `media` namespace is owned by a dedicated `media/prereqs` Application that manages the namespace, shared PV, and shared ConfigMap.

**ArgoCD manages `k8s/bootstrap/` itself.** `make k8s-bootstrap` applies it with `kubectl apply -k` on a new cluster. From then on the `argocd` and `cluster-apps` Applications reconcile it from Git like any other component ([ADR-035](../decisions/035-argocd-self-management.md)). Both apply server-side, because the ApplicationSet CRD exceeds the last-applied-configuration annotation limit. `k8s/bootstrap/restore-lab/` is not self-managed. Its overlay drops both Applications, and `make lab-argocd` and `make lab-apps` apply it.
