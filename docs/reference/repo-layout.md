# Repository Layout

Annotated directory tree. Entries marked "Retired lab" belong to the standing restore lab retired under [ADR-037](../decisions/037-disposable-recovery-drills.md); they stay until roadmap [Phase 1.3](../roadmap/phase-1-foundations.md) removes them.

```
homelab/
├── Makefile                         # All operational commands
├── mkdocs.yml                       # Documentation site config
├── docs-requirements.txt            # MkDocs dependencies
├── renovate.json                    # Renovate dependency update config
├── docs/                            # Documentation source
├── .lab/                            # Ignored drill key, known hosts and recovery files
├── scripts/
│   ├── vault-init.sh                # One-time Vault init + ESO K8s auth setup
│   ├── vault-put-secret.sh          # Patch one Vault field (make vault-put-secret)
│   ├── with-vault.sh                # Run a command against its own Vault port-forward
│   ├── media-keys-adopt.sh          # Copy live media app API keys into Vault
│   ├── vault-snapshot-auth.sh       # Vault identity for the snapshot CronJob
│   ├── vault-restore-test-auth.sh   # Vault AppRole for the restore test's canary
│   ├── packer-build.sh              # Packer build with a temporary Proxmox token
│   ├── render-manifests.sh          # Render every ApplicationSet manifest offline
│   ├── check-appset-contract.py     # Validate config.yml values the ApplicationSet consumes
│   ├── gen-crd-schemas.sh           # Generate kubeconform schemas from Arrchitect, Gateway API and Cilium CRDs
│   ├── check-alert-metrics.sh       # Verify alert selectors match live Prometheus series
│   ├── drill-report.py              # Push a recovery drill's result to the Pushgateway
│   ├── export-recovery-credentials.py # Export AWS recovery credentials from HCP Terraform
│   ├── prepare-etcd-recovery.py     # Prepare inputs from a downloaded etcd recovery set
│   ├── restore-kopia-offsite.py     # Read an offsite Velero snapshot with recovered credentials
│   ├── vault-offsite-copy.py        # Upload and verify a Vault archive in S3
│   ├── vault-file-backup.py         # Copy the retained pre-Raft Vault file backend
│   ├── verify-etcd-recovery.py      # Retired lab: verify an etcd set on the lab control plane
│   ├── recovery_controllers.py      # Retired lab: helpers for verify-etcd-recovery.py
│   ├── recovery_runtime.py          # Retired lab: helpers for verify-etcd-recovery.py
│   ├── verify-native-control-plane.py      # Retired lab
│   ├── quarantine-recovered-workloads.py   # Retired lab
│   ├── bootstrap-recovered-control-plane.py # Retired lab
│   ├── restore-vault-auth.py        # Retired lab: Vault auth in the lab's restored Vault
│   ├── restore-lab-access.sh        # Retired lab: SSH and API access
│   ├── bootstrap-restore-lab.py     # Retired lab: guarded Argo CD bootstrap
│   └── restore-lab-data.py          # Retired lab: rebuild inputs
├── tests/                           # Unit tests for scripts, roles and manifests
│   └── kyverno/                     # Kyverno CLI policy tests
├── packer/
│   └── k8s-node/                    # K8s node VM template
│       ├── k8s-node.pkr.hcl         # Packer build config (proxmox-iso)
│       ├── variables.pkr.hcl        # Variable definitions
│       ├── k8s-node.auto.pkrvars.hcl.example  # Example variables
│       ├── restore-lab.pkrvars.hcl.example    # Retired lab: isolated-bridge build variables
│       ├── playbook.yml             # Ansible provisioner playbook
│       └── http/                    # Ubuntu autoinstall config, attached as a cidata ISO
│           ├── user-data
│           └── meta-data
├── terraform/
│   ├── modules/proxmox-vm/          # Reusable VM module
│   ├── hosts/
│   │   ├── homelabk8s01/            # Production VMs
│   │   │   ├── terraform.tfvars     # Cluster values
│   │   │   ├── terraform.tfvars.example # Minimal example
│   │   │   ├── variables.tf         # Variable definitions
│   │   │   ├── main.tf              # VM provisioning
│   │   │   ├── providers.tf         # Provider config
│   │   │   ├── versions.tf          # Version constraints and HCP Terraform workspace
│   │   │   └── outputs.tf           # Terraform outputs
│   │   └── homelabrestore01/        # Recovery drill machines (make drill-up)
│   └── aws/                         # KMS keys, offsite bucket and IAM users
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
│   │   ├── restore-lab-host.yml     # Drill provisioning identity (make lab-host)
│   │   ├── restore-lab-prepare.yml  # Retired lab: prerequisites
│   │   └── restore-lab.yml          # Retired lab: K8s bootstrap
│   ├── inventory/
│   │   ├── homelabpve01/            # Proxmox host inventory + vaulted vars
│   │   ├── homelabk8s01/            # K8s node inventory + cluster vars
│   │   ├── drill/                   # Recovery drill machines
│   │   └── homelabrestore01/        # Retired lab inventory
│   ├── roles/
│   │   ├── base/                    # Common node setup
│   │   ├── igpu/                    # Intel iGPU driver setup
│   │   ├── nfs/                     # NFS client setup
│   │   ├── k8s_prereqs/             # Container runtime, kubeadm
│   │   ├── k8s_control_plane/       # kubeadm init, API server settings, KMS plugin, Cilium
│   │   ├── k8s_worker/              # kubeadm join
│   │   ├── k8s_upgrade/             # Staged Kubernetes upgrade
│   │   ├── containerd_upgrade/      # Rolling containerd upgrade
│   │   ├── k8s_node_disk/           # Journal caps and kubelet image cleanup
│   │   ├── k8s_iot_nic/             # Workers' IoT VLAN NIC for Multus
│   │   ├── node_unattended_upgrades/ # Daily Ubuntu security and regular updates on nodes
│   │   ├── node_apt_metrics/        # Pending-update metrics for node-exporter
│   │   ├── pve_repos/               # Proxmox repo config
│   │   ├── pve_unattended_upgrades/ # Daily Debian security updates only
│   │   ├── pve_patch_window/        # Monthly full upgrade and reboot
│   │   ├── pve_api_token/           # Proxmox API token
│   │   ├── pve_cloud_init/          # Optional raw cloud-image template
│   │   ├── pve_iommu/               # IOMMU/VFIO setup
│   │   ├── pve_pci_mapping/         # PCI device mapping
│   │   ├── pve_network/             # Bridges and VLAN subinterfaces
│   │   ├── pve_firewall/            # Datacenter and host firewall
│   │   ├── pve_serial_console/      # Host console on AMT Serial-over-LAN
│   │   ├── pve_isolate_cpus/        # Keep faulty CPUs out of scheduling (isolcpus)
│   │   ├── pve_cpufreq/             # CPU governor, energy preference and frequency cap
│   │   ├── pve_guests_retry/        # Retry guest autostart when it fails
│   │   ├── pve_coredump/            # Keep crash dumps (systemd-coredump)
│   │   ├── pve_drill_fence/         # Drill bridge, its firewall, forward proxy, registry caches and time
│   │   ├── pve_restore_lab/         # Drill provisioning identity and template check
│   │   ├── drill_node/              # Fit drill machines to the drill fence
│   │   ├── pve_ups/                 # NUT server for the CyberPower UPS
│   │   ├── pve_node_exporter/       # Host node-exporter and NVMe collector
│   │   ├── pve_disable_ksm/         # Disable KSM (ksmd oops wedges guests)
│   │   ├── pve_disable_wireless/    # Disable the unused AX211 radio
│   │   └── tfc_agent/               # HCP Terraform agent
│   └── group_vars/all/
│       └── vars.yml                 # Global variables and platform version pins
├── k8s/
│   ├── bootstrap/                   # Applied by make k8s-bootstrap, then reconciled by Argo CD
│   │   ├── argocd/                  # Argo CD installation overlay and HTTPRoute
│   │   ├── applicationsets/         # Root ApplicationSet and the two self-managing Applications
│   │   └── restore-lab/             # Retired lab overlays
│   ├── components/
│   │   ├── argocd/                  # Pinned upstream Argo CD install
│   │   ├── gateway-api/             # Gateway API CRDs
│   │   ├── kyverno-policies/        # Shared ValidatingPolicy manifests
│   │   ├── local-path-provisioner/  # Local-path provisioner manifests
│   │   └── recyclarr-config/        # Shared Recyclarr configuration
│   └── clusters/
│       ├── homelabk8s01/
│       │   ├── infrastructure/      # Platform components, one directory per Application
│       │   │   ├── vault/
│       │   │   │   ├── config.yml   # App metadata for ApplicationSet
│       │   │   │   ├── values.yml   # Helm values
│       │   │   │   ├── kustomization.yml # Supporting resources list
│       │   │   │   └── ...          # Supporting resources
│       │   │   ├── alloy/  argocd-notifications/  authentik/  blackbox-exporter/
│       │   │   ├── cert-manager/  descheduler/  etcd-backup/  external-secrets/
│       │   │   ├── garage/  gateway/  gateway-api/  goldilocks/
│       │   │   ├── intel-gpu-operator/  intel-gpu-plugin/  kube-prometheus-stack/
│       │   │   ├── kured/  kyverno/  kyverno-policies/  local-path-provisioner/
│       │   │   ├── loki/  metrics-server/  multus/  network-policies/
│       │   │   ├── nfs-provisioner/  nut-exporter/  pushgateway/  reloader/
│       │   │   └── restore-test/  snmp-exporter/  unpoller/  velero/  vpa/
│       │   └── apps/                # User-facing applications
│       │       ├── arrchitect/      # Media app configuration operator
│       │       ├── home-assistant/
│       │       ├── homepage/
│       │       ├── uptime-kuma/
│       │       └── media/
│       │           ├── prereqs/     # Shared namespace, PV, ConfigMap, API keys
│       │           ├── media-config/ # Arrchitect custom resources
│       │           ├── config-backup/ # Nightly SQLite dumps to NFS
│       │           └── bazarr/  downloads/  exportarr/  flaresolverr/  jellyfin/
│       │               prowlarr/  radarr/  recyclarr/  seerr/  sonarr/  tdarr/  unpackerr/
│       └── homelabrestore01/        # Retired lab Applications
├── .github/workflows/
│   ├── validate.yml                 # Format, lint and validate; manifest render and schemas; Trivy; unit, Kyverno and docs builds
│   └── docs.yml                     # Build and publish the MkDocs site
├── .pre-commit-config.yaml          # Pre-commit hooks
├── .yamllint.yml                    # YAML lint rules
├── .ansible-lint                    # Ansible lint rules
├── .editorconfig                    # Editor settings
├── .gitignore                       # Git ignore rules
├── .terraformignore                 # Files excluded from HCP Terraform uploads
├── .trivyignore.yaml                # Trivy false positive suppressions
├── CONTRIBUTING.md                  # Contribution guide
├── LICENSE
└── README.md                        # Project overview
```

[GitOps](../architecture/gitops.md) explains how the ApplicationSet turns `k8s/clusters/homelabk8s01/` into Applications.
