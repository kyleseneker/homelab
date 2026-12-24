SHELL := /bin/bash
.DEFAULT_GOAL := help

CLUSTER  ?= homelabk8s01
PVE_HOST ?= homelabpve01

TF_DIR       := terraform/hosts/$(CLUSTER)
PACKER_DIR   := packer/k8s-node
ANSIBLE_DIR  := ansible
INVENTORY    := $(ANSIBLE_DIR)/inventory/$(CLUSTER)/hosts.yml
K8S_PLAYBOOK := $(ANSIBLE_DIR)/playbooks/k8s-cluster.yml

export ANSIBLE_CONFIG := $(ANSIBLE_DIR)/ansible.cfg
export KUBECONFIG ?= $(CURDIR)/kubeconfig

CP_IP      = $(shell cd $(TF_DIR) && terraform output -raw control_plane_ip 2>/dev/null || echo "unknown")
CILIUM_VER := $(shell grep k8s_control_plane_cilium_version $(ANSIBLE_DIR)/group_vars/all/vars.yml | awk -F'"' '{print $$2}')
# Production's configuration already uses 1.19 defaults; see the Cilium upgrade runbook.
CILIUM_UPGRADE_COMPAT ?= 1.19

.PHONY: help docs docs-serve

help: ## Show this help
	@grep -E '^[a-zA-Z0-9_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-20s\033[0m %s\n", $$1, $$2}'

# ---------------------------------------------------------------------------
# Documentation
# ---------------------------------------------------------------------------

MKDOCS := .docs-venv/bin/mkdocs

# MkDocs gets its own environment, since Homebrew's Python refuses pip install. Needs Python 3.11.
$(MKDOCS): docs-requirements.txt
	python3 -m venv --clear .docs-venv
	.docs-venv/bin/pip install -q --disable-pip-version-check -r docs-requirements.txt
	@touch $@

docs: $(MKDOCS) ## Build the docs site, failing on a broken link
	$(MKDOCS) build --strict

docs-serve: $(MKDOCS) ## Serve the docs site locally
	$(MKDOCS) serve

# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------

VAULT_FILE    := $(ANSIBLE_DIR)/group_vars/all/vault.yml
VAULT_PW_FILE := .vault-password
VAULT_ARGS    := --vault-password-file ../$(VAULT_PW_FILE)

.PHONY: deps vault-create vault-edit vault-encrypt vault-decrypt

deps: ## Install Ansible Galaxy collections
	ansible-galaxy collection install -r $(ANSIBLE_DIR)/requirements.yml

vault-create: ## Create an empty vault.yml ready for editing and encryption
	@if [ ! -f $(VAULT_PW_FILE) ]; then \
		umask 077; echo "Enter a vault password:" && read -rs pw && printf '%s\n' "$$pw" > $(VAULT_PW_FILE); \
	fi
	@if [ ! -f $(VAULT_FILE) ]; then \
		echo "---" > $(VAULT_FILE); \
		echo "Created $(VAULT_FILE). Add secrets, then run: make vault-encrypt"; \
	else \
		echo "$(VAULT_FILE) already exists"; \
	fi

vault-edit: ## Edit vault.yml (decrypts in-place, re-encrypts on save)
	cd $(ANSIBLE_DIR) && ansible-vault edit $(VAULT_ARGS) group_vars/all/vault.yml

vault-encrypt: ## Encrypt vault.yml
	cd $(ANSIBLE_DIR) && ansible-vault encrypt $(VAULT_ARGS) group_vars/all/vault.yml

vault-decrypt: ## Decrypt vault.yml (for manual editing)
	cd $(ANSIBLE_DIR) && ansible-vault decrypt $(VAULT_ARGS) group_vars/all/vault.yml

# ---------------------------------------------------------------------------
# Packer  (VM template)
# ---------------------------------------------------------------------------

.PHONY: packer-init packer-validate packer-build

packer-init: ## Initialize Packer plugins
	cd $(PACKER_DIR) && packer init .

packer-validate: ## Validate Packer template
	cd $(PACKER_DIR) && packer validate .

packer-build: ## Build K8s node VM template on Proxmox with a temporary build token
	./scripts/packer-build.sh $(PACKER_ARGS)

# ---------------------------------------------------------------------------
# Proxmox host  (override with PVE_HOST=<name>)
# ---------------------------------------------------------------------------

.PHONY: pve-configure pve-firewall pve-network pve-node-exporter pve-ups pve-api-access pve-acme pve-ssh

PLAYBOOK_VAULT_ARGS := $(if $(wildcard $(VAULT_PW_FILE)),$(VAULT_ARGS),)

pve-configure: ## Configure Proxmox host (repos, IOMMU, network, UPS, host metrics, API tokens, TFC agent)
	cd $(ANSIBLE_DIR) && ansible-playbook $(PLAYBOOK_VAULT_ARGS) -i inventory/$(PVE_HOST)/hosts.yml playbooks/pve-host.yml

pve-firewall: ## Apply the Proxmox datacenter firewall switch (ADR-016)
	cd $(ANSIBLE_DIR) && ansible-playbook $(PLAYBOOK_VAULT_ARGS) -i inventory/$(PVE_HOST)/hosts.yml playbooks/pve-host.yml --tags pve_firewall

pve-network: ## Apply Proxmox host networking; console-attended (ADR-016)
	cd $(ANSIBLE_DIR) && ansible-playbook $(PLAYBOOK_VAULT_ARGS) -i inventory/$(PVE_HOST)/hosts.yml playbooks/pve-host.yml --tags pve_network

pve-node-exporter: ## Install node-exporter and the NVMe collector on the Proxmox host
	cd $(ANSIBLE_DIR) && ansible-playbook $(PLAYBOOK_VAULT_ARGS) -i inventory/$(PVE_HOST)/hosts.yml playbooks/pve-host.yml --tags pve_node_exporter

pve-ups: ## Configure the UPS driver, NUT server and shutdown monitor on the Proxmox host
	cd $(ANSIBLE_DIR) && ansible-playbook $(PLAYBOOK_VAULT_ARGS) -i inventory/$(PVE_HOST)/hosts.yml playbooks/pve-host.yml --tags pve_ups

pve-acme: ## Order the Proxmox API certificate with Proxmox's ACME client and track its expiry
	cd $(ANSIBLE_DIR) && ansible-playbook $(PLAYBOOK_VAULT_ARGS) -i inventory/$(PVE_HOST)/hosts.yml playbooks/pve-host.yml --tags pve_acme

pve-api-access: ## Apply the Terraform and CSI identities on Proxmox (roles, pool, tokens)
	cd $(ANSIBLE_DIR) && ansible-playbook $(PLAYBOOK_VAULT_ARGS) -i inventory/$(PVE_HOST)/hosts.yml playbooks/pve-host.yml --tags pve_api_token,pve_csi_access

pve-ssh: ## SSH into Proxmox host
	ssh root@$$(cd $(ANSIBLE_DIR) && grep ansible_host inventory/$(PVE_HOST)/hosts.yml | head -1 | awk '{print $$2}')

# ---------------------------------------------------------------------------
# Kubernetes cluster  (override with CLUSTER=<name>)
# ---------------------------------------------------------------------------

SECRET_PATH ?=
KEY ?=
VAL ?=

.PHONY: k8s-init k8s-plan k8s-infra k8s-control-plane k8s-configure k8s-deploy k8s-destroy k8s-bootstrap k8s-iot-nic k8s-node-disk k8s-node-topology cilium-upgrade k8s-backup k8s-backup-status k8s-restore k8s-kubeconfig k8s-ssh-cp k8s-render k8s-crd-schemas k8s-check-alerts vault-init vault-put-secret vault-status media-keys-adopt aws-init aws-plan aws-apply

k8s-init: ## Initialize Terraform for K8s VMs
	terraform -chdir=$(TF_DIR) init

k8s-plan: ## Preview K8s VM changes
	terraform -chdir=$(TF_DIR) plan

k8s-infra: ## Provision K8s VMs on Proxmox
	terraform -chdir=$(TF_DIR) apply

k8s-control-plane: ## Apply control-plane settings only (API server, KMS plugin)
	cd $(ANSIBLE_DIR) && ansible-playbook $(PLAYBOOK_VAULT_ARGS) -i inventory/$(CLUSTER)/hosts.yml playbooks/k8s-control-plane.yml

k8s-configure: ## Bootstrap K8s cluster via Ansible
	cd $(ANSIBLE_DIR) && ansible-playbook $(PLAYBOOK_VAULT_ARGS) -i inventory/$(CLUSTER)/hosts.yml playbooks/k8s-cluster.yml

k8s-deploy: ## Full deploy: VMs + cluster + kubeconfig + ArgoCD
	$(MAKE) k8s-infra
	$(MAKE) k8s-configure
	$(MAKE) k8s-kubeconfig
	$(MAKE) k8s-bootstrap

k8s-destroy: ## Tear down all K8s VMs
	terraform -chdir=$(TF_DIR) destroy

k8s-bootstrap: ## Install ArgoCD and its self-managing Applications (new cluster or repair)
	kubectl apply -k k8s/bootstrap/argocd/ --server-side --force-conflicts
	@echo "Waiting for ArgoCD to be ready..."
	kubectl -n argocd wait --for=condition=available deployment/argocd-server --timeout=300s
	kubectl apply -k k8s/bootstrap/applicationsets/ --server-side --force-conflicts

k8s-backup: ## Trigger an on-demand Velero backup of all namespaces
	velero backup create manual-$$(date +%Y%m%d-%H%M%S) \
		--default-volumes-to-fs-backup \
		--resource-policies-configmap velero-volume-policy \
		--exclude-namespaces kube-system,kube-public
	@echo "Backup started. Run 'make k8s-backup-status' to check progress."

k8s-backup-status: ## Show Velero backup status
	velero backup get
	@echo ""
	velero schedule get

k8s-restore: ## List available Velero backups for restore
	@echo "Available backups:"
	@velero backup get
	@echo ""
	@echo "To restore, run: velero restore create --from-backup <backup-name>"

k8s-kubeconfig: ## Copy kubeconfig from control plane to local machine
	scp media@$(CP_IP):~/.kube/config "$(KUBECONFIG)"
	chmod 600 "$(KUBECONFIG)"
	@echo "Run: export KUBECONFIG=$$(pwd)/kubeconfig"

k8s-iot-nic: ## Configure the workers' IoT VLAN NIC for Multus attachments (ADR-028)
	cd $(ANSIBLE_DIR) && ansible-playbook $(PLAYBOOK_VAULT_ARGS) -i inventory/$(CLUSTER)/hosts.yml playbooks/k8s-cluster.yml --tags k8s_iot_nic --limit workers

k8s-node-disk: ## Cap node journals and set kubelet image cleanup, one node at a time
	cd $(ANSIBLE_DIR) && ansible-playbook $(PLAYBOOK_VAULT_ARGS) -i inventory/$(CLUSTER)/hosts.yml playbooks/k8s-cluster.yml --tags k8s_node_disk

k8s-node-topology: ## Set the kubelet's Proxmox region and zone labels (ADR-040)
	cd $(ANSIBLE_DIR) && ansible-playbook $(PLAYBOOK_VAULT_ARGS) -i inventory/$(CLUSTER)/hosts.yml playbooks/k8s-cluster.yml --tags k8s_node_topology

cilium-upgrade: ## Upgrade Cilium and enable Gateway API + L2 announcements on existing cluster
	cilium upgrade --version $(CILIUM_VER) --values ansible/roles/k8s_control_plane/files/cilium-values.yml --set k8sServiceHost=$(CP_IP) --set k8sServicePort=6443 --set upgradeCompatibility=$(CILIUM_UPGRADE_COMPAT)
	@# The workloads carry no ConfigMap checksum, so restart them to apply cilium-config changes.
	kubectl -n kube-system rollout restart daemonset/cilium daemonset/cilium-envoy deployment/cilium-operator
	kubectl -n kube-system rollout status daemonset/cilium --timeout=10m
	kubectl -n kube-system rollout status daemonset/cilium-envoy --timeout=10m
	kubectl -n kube-system rollout status deployment/cilium-operator --timeout=5m
	cilium status --wait

k8s-ssh-cp: ## SSH into control plane
	ssh media@$(CP_IP)

# ---------------------------------------------------------------------------
# HashiCorp Vault  (secrets backend for External Secrets Operator)
# ---------------------------------------------------------------------------

VAULT_NS ?= vault

k8s-render: ## Render every ApplicationSet manifest locally (same check CI runs)
	./scripts/render-manifests.sh

k8s-check-alerts: ## Audit current series referenced by local alert and recording rules
	./scripts/check-alert-metrics.sh

k8s-crd-schemas: ## Generate kubeconform schemas from the Arrchitect chart, Gateway API and Cilium CRDs
	./scripts/gen-crd-schemas.sh

vault-init: ## Initialize Vault and configure ESO integration (one-time)
	./scripts/vault-init.sh

export SECRET_PATH KEY VAL VAULT_NS

vault-put-secret: ## Patch one Vault key safely (set SECRET_PATH and KEY; prompts for the value)
	@./scripts/with-vault.sh ./scripts/vault-put-secret.sh

media-keys-adopt: ## Adopt live *arr keys into Vault without replacing sibling keys
	@./scripts/with-vault.sh ./scripts/media-keys-adopt.sh

vault-status: ## Show Vault seal status
	@./scripts/with-vault.sh vault status

# ---------------------------------------------------------------------------
# AWS  (KMS key + IAM user for Vault auto-unseal)
# ---------------------------------------------------------------------------

AWS_TF_DIR := terraform/aws

aws-init: ## Initialize Terraform for AWS resources
	terraform -chdir=$(AWS_TF_DIR) init

aws-plan: ## Preview AWS resource changes
	terraform -chdir=$(AWS_TF_DIR) plan

aws-apply: ## Provision AWS KMS key and IAM user for Vault auto-unseal
	terraform -chdir=$(AWS_TF_DIR) apply

# ---------------------------------------------------------------------------
# Recovery drills (ADR-037)
# ---------------------------------------------------------------------------

DRILL_TF_DIR := terraform/hosts/drills
DRILL        ?= control-plane
DRILL_HOST   ?= 172.26.0.20
DRILL_SSH    := ssh -i .lab/id_ed25519 -o IdentitiesOnly=yes -o UserKnownHostsFile=.lab/drill_known_hosts \
	-o StrictHostKeyChecking=accept-new \
	-o ProxyCommand="ssh -i ~/.ssh/id_ed25519_homelab -o IdentitiesOnly=yes -o BatchMode=yes -W %h:%p root@192.168.10.2"
DRILL_KUBECONFIG := $(CURDIR)/.lab/kubeconfig
DRILL_COPY   := .lab/offsite-copy
drill_aws     = env -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_SESSION_TOKEN \
	AWS_PROFILE=default AWS_CONFIG_FILE=/dev/null AWS_REGION=us-east-1 AWS_SHARED_CREDENTIALS_FILE=$(1) aws

.PHONY: drill-fence drill-fence-check drill-access drill-permissions drill-init drill-up drill-node drill-ssh drill-down \
	drill-cluster drill-tunnel drill-kubeconfig drill-gpu drill-bootstrap drill-copy

drill-fence: ## Fence the drill bridge: forward proxy, registry caches and time (apply pve-firewall first)
	cd $(ANSIBLE_DIR) && ansible-playbook $(PLAYBOOK_VAULT_ARGS) -i inventory/$(PVE_HOST)/hosts.yml playbooks/drill-fence.yml

drill-fence-check: ## Prove the drill fence from a scratch address on its bridge
	ssh -i ~/.ssh/id_ed25519_homelab -o IdentitiesOnly=yes root@$$(cd $(ANSIBLE_DIR) && grep ansible_host inventory/$(PVE_HOST)/hosts.yml | head -1 | awk '{print $$2}') /usr/local/sbin/drill-fence-check

drill-access: ## Configure the drill identity on Proxmox and check the template
	cd $(ANSIBLE_DIR) && ansible-playbook $(PLAYBOOK_VAULT_ARGS) -i inventory/$(PVE_HOST)/hosts.yml playbooks/drill-access.yml

drill-permissions: ## Restore the drill identity's VM permissions, which Proxmox drops with each deleted VM
	cd $(ANSIBLE_DIR) && ansible-playbook $(PLAYBOOK_VAULT_ARGS) -i inventory/$(PVE_HOST)/hosts.yml playbooks/drill-access.yml --tags drill_permissions

drill-init: ## Initialize the drill Terraform workspace
	terraform -chdir=$(DRILL_TF_DIR) init

drill-up: drill-permissions ## Create a drill's machines behind the fence (DRILL=control-plane or rebuild)
	terraform -chdir=$(DRILL_TF_DIR) apply -var drill=$(DRILL)

drill-node: ## Fit a drill's machines to the fence and start the site's stand-ins (TAGS=drill_kms_proxy after restoring the KMS plugin)
	cd $(ANSIBLE_DIR) && ansible-playbook $(PLAYBOOK_VAULT_ARGS) -i inventory/drill/$(DRILL).yml playbooks/drill-node.yml $(if $(TAGS),--tags $(TAGS),)

drill-cluster: ## Build the rebuild drill's cluster with production's playbook
	cd $(ANSIBLE_DIR) && ansible-playbook $(PLAYBOOK_VAULT_ARGS) -i inventory/drill/rebuild.yml playbooks/k8s-cluster.yml

drill-tunnel: ## Forward the drill's API server to localhost:16443 and its offsite bucket to :13900 (runs until stopped)
	ssh -i ~/.ssh/id_ed25519_homelab -o IdentitiesOnly=yes -o ExitOnForwardFailure=yes -N \
		-L 16443:172.26.0.20:6443 -L 13900:172.26.0.30:3900 root@192.168.10.2

drill-kubeconfig: ## Copy the drill cluster's kubeconfig to .lab/kubeconfig, reached through drill-tunnel
	umask 077 && $(DRILL_SSH) drill@172.26.0.20 'sudo cat /home/media/.kube/config' > $(DRILL_KUBECONFIG)
	kubectl --kubeconfig $(DRILL_KUBECONFIG) config set-cluster kubernetes \
		--server https://127.0.0.1:16443 --tls-server-name kubernetes

drill-gpu: ## Stand in for production's iGPU on the drill's node-3
	kubectl --kubeconfig $(DRILL_KUBECONFIG) label node homelabk8s01-node-3 gpu=intel --overwrite
	kubectl --kubeconfig $(DRILL_KUBECONFIG) patch node homelabk8s01-node-3 --subresource=status --type=json \
		-p '[{"op": "add", "path": "/status/capacity/gpu.intel.com~1i915", "value": "5"}]'

drill-bootstrap: ## Install Argo CD and the drill overlay's self-managing Applications
	kubectl --kubeconfig $(DRILL_KUBECONFIG) apply -k k8s/drills/argocd/ --server-side --force-conflicts
	kubectl --kubeconfig $(DRILL_KUBECONFIG) -n argocd wait --for=condition=available deployment/argocd-server --timeout=300s
	kubectl --kubeconfig $(DRILL_KUBECONFIG) apply -k k8s/drills/bootstrap/ --server-side --force-conflicts

drill-copy: ## Copy the Velero offsite backups with the read-only drill user, then onto the site's bucket through drill-tunnel
	$(call drill_aws,.lab/recovery-credentials/drill-reader.credentials) s3 sync \
		s3://velero-offsite-homelab/velero/ $(DRILL_COPY)/velero/
	$(call drill_aws,.lab/drill-site-s3.credentials) s3 sync --endpoint-url http://127.0.0.1:13900 \
		$(DRILL_COPY)/ s3://velero-offsite-homelab/

drill-ssh: ## SSH to a drill machine through Proxmox (DRILL_HOST=172.26.0.20, optional CMD)
	$(DRILL_SSH) drill@$(DRILL_HOST) $(if $(CMD),'$(CMD)')

drill-down: ## Destroy every drill machine and its local copies
	terraform -chdir=$(DRILL_TF_DIR) apply -var drill=
	rm -rf .lab/drill_known_hosts .lab/drill-site-s3.credentials $(DRILL_KUBECONFIG) $(DRILL_COPY)
