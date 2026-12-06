# Disaster Recovery

Choose recovery based on what survived. An etcd restore recovers the old Kubernetes control-plane state, but does not recover application volume data. A fresh cluster with Velero restores is a separate path; do not run `kubeadm init` over an etcd recovery in progress.

## Complete Cluster Rebuild

### Prerequisites

Keep these outside Kubernetes and Vault itself:

- This repository, Ansible vault password, Terraform/PVE credentials, and access to replacement compute/storage.
- Vault root/recovery material, the original AWS KMS key ID, and working credentials permitted to decrypt with that key.
- The etcd encryption key and working credentials for it ([ADR-036](../decisions/036-etcd-secret-encryption.md)). The control-plane role reads the credentials from the Ansible vault; the export helper below recovers them from Terraform if that copy is gone.
- AWS offsite credentials in a protected shared-credentials file, and the backup bucket/location/prefix details.
- A tested Vault data backup, application restore records, and recent etcd snapshot/PKI pairs.
- The NAS exports and retained PV directory mappings. Garage runs **inside Kubernetes** with object data on NFS; it is not a separate NAS service.

KMS auto-unseal decrypts existing Vault storage. It does not reconstruct lost Vault data or initialize a new empty Vault. Daily [native S3 snapshots](backup-and-restore.md#production-native-snapshots) provide the current recovery path. A production snapshot passed isolated restoration, KMS auto-unseal, original-identity and authenticated-read checks. Retained quiesced file archives are historical fallback material. The HCP credential path below is independent of Kubernetes and Vault.

### Recover AWS Credentials from HCP Terraform

The `homelab-aws` workspace in the `kyleseneker` HCP organization already holds the
KMS auto-unseal and Velero offsite IAM credentials as Terraform outputs. With a
working HCP account/CLI token, recover them without contacting Kubernetes or Vault:

```bash
make aws-init
mkdir -p .lab
python3 scripts/export-recovery-credentials.py --output-dir .lab/recovery-credentials
```

The output directory must be new. The helper creates it with mode 0700 and writes
`vault-kms.env`, `velero-offsite.credentials`, `etcd-encryption.credentials` and
non-secret `metadata.json` with mode 0600. `etcd-encryption.credentials` has the
same format as the KMS plugin's credentials file, and `metadata.json` records the
etcd encryption key ARN. It captures Terraform output privately and never prints credentials.
The region comes from the original KMS key ARN. The env/credentials files can be
used directly by the bootstrap commands below. Do not commit or paste them into
logs; keep any long-term copy in protected recovery storage outside the homelab.

This path was tested without production Kubernetes access: the KMS credentials
successfully encrypted/decrypted a random nonce and matched the credentials used
by the restored Vault's auto-unseal; the S3 credentials successfully listed the
existing offsite backup prefix. The existing local Vault CLI token also
successfully administered the restored instance. This establishes a working
external credential source, not an offline recovery kit. Preserve HCP account/MFA
recovery, its CLI token or another authorized login, and Vault administrative or
recovery material separately. An HCP outage or loss of that account still requires
an independently protected copy. The local `.lab` export alone is not that copy.

### Procedure

1. Recreate compute and Kubernetes first, leaving ArgoCD bootstrap until recovery dependencies are prepared:

    ```bash
    make k8s-infra
    make k8s-configure
    make k8s-kubeconfig
    export KUBECONFIG="$(pwd)/kubeconfig"
    ```

2. Restore NAS exports or provide replacement NFS storage. If the NAS survived, inventory retained PV paths and rebind the intended directories. Dynamic provisioning creates new directories; `Retain` alone does not reconnect a replacement PVC to its old data. For a local Garage restore, recover its data directory, latest metadata snapshot and credentials before expecting the bucket to appear.

3. Bootstrap only the storage/backup dependencies needed for recovery, using the pinned versions and values from Git. Keep ordinary workloads and ApplicationSet self-heal/prune paused until their data is restored. Do not wait for all applications to become healthy: Vault → ESO → backup credentials is a circular dependency on a blank cluster.

4. Seed the required bootstrap credentials directly from protected files held outside the cluster. The Vault env file must contain `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_REGION`, and `VAULT_AWSKMS_SEAL_KEY_ID`. The Velero file uses AWS shared-credentials format:

    ```bash
    kubectl create namespace vault --dry-run=client -o yaml | kubectl apply -f -
    kubectl create secret generic vault-aws-kms -n vault \
      --from-env-file=/secure/vault-kms.env --dry-run=client -o yaml | kubectl apply -f -
    kubectl create namespace backups --dry-run=client -o yaml | kubectl apply -f -
    kubectl create secret generic velero-offsite-credentials -n backups \
      --from-file=cloud=/secure/velero-offsite.credentials --dry-run=client -o yaml | kubectl apply -f -
    ```

    Velero's chart also references `velero-local-credentials` (Garage); provide that credential file or a temporary recovery values override that uses only offsite. Recoveries from S3 do not require a healthy local location. Do not commit bootstrap credential files or capture the generated Secret YAML in logs.

5. Recover Vault from a [native S3 snapshot](backup-and-restore.md#production-native-snapshots) into a new local Raft target, or rebind surviving Raft storage. Native snapshot restoration initializes only a new empty target before importing; never initialize surviving or migrated data. The retained [file archive](backup-and-restore.md#offsite-vault-archive) is a historical fallback that needs the file-backend restore and Raft migration stages. Direct snapshots can be downloaded without Velero, Garage or Kopia. Start Velero and its node agents for the remaining application backups, confirm the offsite location is `Available`, and let it synchronize backup metadata. Use the original KMS key, then verify `vault status` reports initialized and unsealed. **Do not run `make vault-init` on data intended for recovery.** If no usable Vault backup remains, explicitly take the full Vault data-loss path below.

6. Re-establish ESO's Kubernetes authentication and policy/binding for the new cluster before relying on Secret synchronization. A recovered Vault may retain old cluster authentication configuration. Confirm ExternalSecrets are ready without printing their contents.

7. Inspect available backup contents and choose a recovery point:

    ```bash
    velero --namespace backups backup get
    velero --namespace backups backup describe <backup-name> --details
    velero --namespace backups backup-location get
    ```

    Select an offsite backup by its storage location in the output. Restore application namespaces selectively into empty targets; review cluster-scoped resources and avoid restoring old PV node affinity or admission/networking resources indiscriminately. Use the local-path database procedure in [Backup & Restore](backup-and-restore.md#restoring-local-path-application-databases). A `Completed` Velero Restore does not copy database dumps into the applications' local PVCs automatically.

8. Validate data and authentication before resuming ArgoCD. Check Vault reads through ESO, application logins, library contents, downloads through VPN, and one representative playback. Re-adopt generated media API keys and validate Seerr profile IDs if application databases were reinitialized. Resume GitOps in stages and inspect drift before allowing prune.

This is a recovery sequence, not a fully automated or demonstrated cold-rebuild procedure. Record the exact recovery overrides and restore outcomes during a drill before considering the roadmap item complete.

## etcd Restore (Control Plane Corruption)

This procedure is for the current **single-member** kubeadm control plane with its original member name/address and PKI intact. If the node is lost, follow [Lost Control-Plane Node](#lost-control-plane-node), which restores its identity first, or use a fresh cluster/Velero restore instead.

Secrets in every snapshot are encrypted with the production KMS key, so the restored API server reads them only through the KMS plugin. The control-plane archive restores the encryption configuration and the plugin's static pod manifest. The plugin's credentials are not in any backup: a replaced node gets them from the Ansible vault or the Terraform export above.

1. Obtain the snapshot from NAS or S3 without depending on a working Kubernetes API. On the control-plane host, put it at `/var/tmp/etcd-recovery/snapshot.db` with restrictive permissions. Retrieve the matching PKI tarball if certificates are lost; restore only that PKI after preserving any current files. Do not overwrite working certificates unnecessarily.

2. Record the `--name`, `--initial-advertise-peer-urls`, `--initial-cluster`, `--data-dir`, and image from `/etc/kubernetes/manifests/etcd.yaml`. The pinned kubeadm 1.35.10 default is `registry.k8s.io/etcd:3.6.6-0`; verify the actual manifest before selecting a restore utility. This image ships both `/usr/local/bin/etcdctl` and `etcdutl` 3.6.6. In etcd 3.6, `etcdctl snapshot` only saves snapshots; use `etcdutl` for status and restore, which supports the revision-bump and compaction flags below. Recheck the shipped binaries and flags when changing versions. Prepare all artifacts before stopping the API.

3. On the control plane, move all control-plane manifests to a persistent directory **outside** the watched manifest directory. Keep kubelet running so it removes the static pods:

    ```bash
    RECOVERY_DIR="/var/tmp/etcd-recovery-$(date -u +%Y%m%dT%H%M%SZ)"
    sudo mkdir -m 0700 "$RECOVERY_DIR"
    for component in kube-apiserver kube-controller-manager kube-scheduler etcd; do
      sudo mv "/etc/kubernetes/manifests/${component}.yaml" "$RECOVERY_DIR/"
    done
    sudo crictl ps
    ```

    Wait until all four old containers have stopped before touching the data directory. Preserve the printed recovery-directory path for restart/rollback. Leave `aws-encryption-provider.yaml` in the manifest directory; the plugin keeps running and holds no cluster state.

4. Verify the snapshot, then restore into a **new** data directory. Set the member variables to the exact values recorded from the original manifest; the values below are placeholders, not commands to paste unchanged:

    ```bash
    ETCD_IMAGE=registry.k8s.io/etcd:3.6.6-0
    ETCD_NAME='<original --name>'
    ETCD_PEER_URL='<original --initial-advertise-peer-urls>'
    ETCD_INITIAL_CLUSTER="${ETCD_NAME}=${ETCD_PEER_URL}"
    sudo test ! -e /var/lib/etcd-restore
    sudo ctr -n k8s.io run --rm \
      --mount type=bind,src=/var/tmp/etcd-recovery,dst=/recovery,options=rbind:ro \
      "$ETCD_IMAGE" etcd-snapshot-check \
      /usr/local/bin/etcdutl snapshot status /recovery/snapshot.db --write-out=table
    sudo ctr -n k8s.io run --rm \
      --mount type=bind,src=/var/tmp/etcd-recovery,dst=/recovery,options=rbind:ro \
      --mount type=bind,src=/var/lib,dst=/var/lib,options=rbind:rw \
      "$ETCD_IMAGE" etcd-restore \
      /usr/local/bin/etcdutl snapshot restore /recovery/snapshot.db \
        --data-dir=/var/lib/etcd-restore \
        --name="$ETCD_NAME" \
        --initial-advertise-peer-urls="$ETCD_PEER_URL" \
        --initial-cluster="$ETCD_INITIAL_CLUSTER" \
        --bump-revision=1000000000 --mark-compacted
    ```

    Stop on any failure; do not bypass hash validation. The revision bump and compaction invalidate stale Kubernetes watch caches. Increase the bump if snapshot age/write rate could exceed it. The [etcd 3.6 recovery guide](https://etcd.io/docs/v3.6/op-guide/recovery/) explains membership and revision handling.

5. Preserve the old data directory and switch only after restore succeeds:

    ```bash
    sudo mv /var/lib/etcd "/var/lib/etcd-before-restore-$(date -u +%Y%m%dT%H%M%SZ)"
    sudo mv /var/lib/etcd-restore /var/lib/etcd
    sudo mv "$RECOVERY_DIR/etcd.yaml" /etc/kubernetes/manifests/
    ```

    Verify etcd starts healthy through `crictl` logs and an authenticated endpoint health check, and that the KMS plugin reaches AWS (`curl -fsS http://127.0.0.1:8083/healthz` on the node prints `ok`), before returning the remaining manifests:

    ```bash
    for component in kube-apiserver kube-controller-manager kube-scheduler; do
      sudo mv "$RECOVERY_DIR/${component}.yaml" /etc/kubernetes/manifests/
    done
    sudo kubectl --kubeconfig /etc/kubernetes/admin.conf get nodes
    sudo kubectl --kubeconfig /etc/kubernetes/admin.conf get pods -A
    sudo kubectl --kubeconfig /etc/kubernetes/admin.conf get --raw='/readyz?verbose' | grep kms-providers
    ```

    `kms-providers` must report `ok`. Until it does, the API server serves every resource except Secrets.

6. Inspect reconciliation and Secret rotations since the snapshot. Keep the old data and manifests until recovery is validated. A rollback requires stopping the same static pods first, moving the failed restored directory aside, and putting the preserved directory back; never swap a live etcd data directory.

### Lost Control-Plane Node

The offsite [recovery set](../infrastructure/etcd-backup.md#restore) holds the control plane's identity: its PKI, static-pod manifests, kubelet and kubeadm configuration, and encryption configuration. A replacement node takes production's hostname and address, gets that identity back, and then has its etcd data restored as above. Never run `make k8s-configure` or `make k8s-control-plane` against it: the control-plane role runs `kubeadm init` on a node without `/etc/kubernetes/admin.conf`, which creates a new, empty cluster.

1. Recreate the VM from the Packer template with its original name, ID and address:

    ```bash
    terraform -chdir=terraform/hosts/homelabk8s01 apply \
      -replace='module.vm["homelabk8s01-node-1"].proxmox_virtual_environment_vm.vm'
    ```

2. On a workstation, [export the AWS credentials](#recover-aws-credentials-from-hcp-terraform) if the Ansible vault copy is gone. Download the newest complete recovery set from `s3://velero-offsite-homelab/etcd-snapshots/` with `velero-offsite.credentials`: a `recovery-<timestamp>.json` manifest and the three files it names. Verify and unpack it, and add the KMS plugin's credentials:

    ```bash
    python3 scripts/prepare-etcd-recovery.py \
      --manifest <download>/recovery-<timestamp>.json --output .lab/etcd-recovery-<timestamp>
    install -m 0600 .lab/recovery-credentials/etcd-encryption.credentials .lab/etcd-recovery-<timestamp>/
    ```

3. Copy the directory to the node as `/var/tmp/etcd-recovery`, owned by root with mode 0700:

    ```bash
    tar -C .lab/etcd-recovery-<timestamp> -cf - . | ssh <node> \
      'sudo install -d -m 0700 /var/tmp/etcd-recovery && sudo tar --no-same-owner -C /var/tmp/etcd-recovery -xf -'
    ```

4. On the node, open a root shell with `sudo -i`, since the recovery directory is root's, and run the remaining steps there. Restore the identity. The KMS plugin's manifest goes in place now; the other four manifests stay in the recovery directory until etcd is restored:

    ```bash
    cd /var/tmp/etcd-recovery
    tar --no-same-owner -xzf pki.tar.gz -C /etc/kubernetes
    cp -a control-plane/etc/kubernetes/{controller-manager.conf,scheduler.conf,kubeadm-config.yml,audit,encryption} /etc/kubernetes/
    cp -a control-plane/var/lib/kubelet/{config.yaml,kubeadm-flags.env} /var/lib/kubelet/
    cp -a control-plane/etc/default/kubelet /etc/default/kubelet
    install -d -m 0700 /etc/aws-encryption-provider
    install -m 0600 etcd-encryption.credentials /etc/aws-encryption-provider/credentials
    cp -a control-plane/etc/kubernetes/manifests/aws-encryption-provider.yaml /etc/kubernetes/manifests/
    diff control-plane/etc/containerd/config.toml /etc/containerd/config.toml
    ```

    A node keeps the containerd configuration it was built with, so the archived file can be an older schema version than the template's. Check that `SystemdCgroup` and `sandbox` do not differ, and keep the template's.

5. Regenerate the admin and kubelet credentials, which the backup leaves out, and start the kubelet. The version comes from the restored API server manifest, so kubeadm does not look it up online:

    ```bash
    K8S_VERSION="$(sed -n 's|.*image: registry.k8s.io/kube-apiserver:||p' control-plane/etc/kubernetes/manifests/kube-apiserver.yaml)"
    kubeadm init phase kubeconfig admin \
      --apiserver-advertise-address 192.168.10.50 --kubernetes-version "$K8S_VERSION"
    kubeadm init phase kubeconfig kubelet \
      --apiserver-advertise-address 192.168.10.50 --kubernetes-version "$K8S_VERSION" \
      --node-name homelabk8s01-node-1
    systemctl restart kubelet
    curl -fsS http://127.0.0.1:8083/healthz
    ```

    The kubelet starts the KMS plugin, whose health check prints `ok` once it reaches AWS.

6. Restore etcd with [step 4](#etcd-restore-control-plane-corruption) above, taking the image and member values from `control-plane/etc/kubernetes/manifests/etcd.yaml`. Pull the image first with `ctr -n k8s.io images pull "$ETCD_IMAGE"`, since `ctr run` does not pull. Templates built before `k8s_prereqs` installed `cri-tools` have no `crictl`, and `ctr` works on any node. The restore's bind mount leaves an empty `/var/lib/etcd` behind. `mv -T` replaces an empty directory and refuses one with data in it. Check the data before starting etcd:

    ```bash
    mv -T /var/lib/etcd-restore /var/lib/etcd
    ls /var/lib/etcd
    du -h /var/lib/etcd/member/snap/db
    cp control-plane/etc/kubernetes/manifests/etcd.yaml /etc/kubernetes/manifests/
    ```

    `ls` must show only `member`, and the database must be about the snapshot's size. etcd also starts healthy on an empty directory, and the API server then builds a new, empty cluster that passes every health check, `kms-providers` included.

7. Give etcd a few seconds, then return the other manifests and check that Secrets decrypt:

    ```bash
    for component in kube-apiserver kube-controller-manager kube-scheduler; do
      cp "control-plane/etc/kubernetes/manifests/${component}.yaml" /etc/kubernetes/manifests/
    done
    until curl -ksf https://127.0.0.1:6443/readyz >/dev/null; do sleep 2; done
    kubectl --kubeconfig /etc/kubernetes/admin.conf get --raw='/readyz?verbose' | grep kms-providers
    kubectl --kubeconfig /etc/kubernetes/admin.conf get nodes
    kubectl --kubeconfig /etc/kubernetes/admin.conf get secrets -A --no-headers | wc -l
    ```

    `kms-providers` must report `ok`. Listing every Secret decrypts each one, so a count without errors proves the KMS path. The nodes must show their original ages: an admin request refused as forbidden, or nodes only minutes old, mean etcd started empty. Surviving workers reconnect on their own: the CA and address are unchanged. Inspect reconciliation as in the etcd restore's last step, then delete `/var/tmp/etcd-recovery` and the workstation copy, which hold the cluster's keys.

### Isolated etcd and API Verification

`scripts/verify-etcd-recovery.py` checks a production snapshot/PKI pair on
`homelabrestore01-node-1` without replacing the lab's control plane. It runs only
as root on that exact lab hostname, refuses an existing work directory, validates
archive paths, and creates a separate network namespace containing only loopback.
The original production API address exists only on that namespace's loopback;
there is no interface or route to either cluster or the internet. The default
check runs only etcd/API. `--controllers` also starts the recovered controller
manager and scheduler for a bounded bootstrap/scheduling test; neither mode
connects a kubelet or executes recovered workloads. `--runtime` additionally
connects a real kubelet with the issued certificate and runs one inert pause Pod
after stopping the recovered controllers.

To repeat the drill:

For backups with a completion manifest, use the [offline input preparation helper](../infrastructure/etcd-backup.md#restore)
first. It supplies the files below from the downloaded snapshot, PKI and host
configuration archives, without reading the live control plane. Transfer its
private output and the verifier scripts to the lab over administrative SSH.

1. For a legacy two-file backup, retrieve a matching `snapshot-<timestamp>.db` and `pki-<timestamp>.tar.gz` from
   `s3://velero-offsite-homelab/etcd-snapshots/` with independently recovered S3
   credentials. Record their versions and SHA-256 values. Both contain sensitive
   recovery material; use private directories and never print contents.
2. Prepare a root-owned **0700** input directory on the lab control plane with
   these files: `snapshot.db`, `pki.tar.gz`, `etcd-source.json`,
   `kube-apiserver-source.json`, and `audit-policy.yml`. Each source JSON document
   contains `image` and `command` from the corresponding original static-pod
   container. The offline helper derives these from the configuration archive. For legacy
   backups, capture them before an outage; the verified images are etcd
   `3.5.15-0` and kube-apiserver `v1.31.4`. Use the archived audit policy; for legacy backups, use the repository's
   `ansible/roles/k8s_control_plane/templates/audit-policy.yml.j2`. Transfer the verifier through the same administrative SSH path.
   For `--controllers`, also copy `scripts/recovery_controllers.py` beside it and
   provide `kube-controller-manager-source.json` and `kube-scheduler-source.json`
   with the same `image`/`command` structure from the original static pods.
   For `--runtime`, also copy `scripts/recovery_runtime.py`; it requires Python
   3.11 or newer, kubelet 1.31.4 and containerd 2.3.5 on the lab node.
3. Ensure the lab has headroom for the temporary processes. The verifier limits
   running etcd/API memory to 384/1280 MiB and one CPU each. Controller mode adds
   256/128 MiB limits and refuses to start without another 512 MiB available after
   etcd/API are ready. On the lab host, run:

    ```bash
    sudo python3 /var/tmp/homelab-etcd-recovery-input/verify-etcd-recovery.py \
      --source /var/tmp/homelab-etcd-recovery-input \
      --work /var/tmp/homelab-etcd-recovery-check
    ```

   Add `--export-kopia-password` to save only the recovered Velero repository
   password as mode-0600 `kopia-password` in the work directory. This supports
   [independent offsite volume retrieval](backup-and-restore.md#independent-repository-credential-recovery)
   without querying production. Treat this optional output as sensitive recovery
   material and delete it with the copied PKI after use.

   Add `--controllers` to test restored leader election, Deployment/ReplicaSet/Pod
   creation and scheduler binding. It regenerates one-day controller client
   certificates from the backed-up CA using their original identities and RBAC.
   A temporary bootstrap token requests a kubelet client certificate through the
   recovered API; built-in controllers must approve and sign it automatically.
   The issued identity registers a test Node, updates its status and is denied
   unrelated Secret listing. The test supplies Node status itself; this is a
   protocol fixture, not a running kubelet. A single pause Pod is scheduled to
   that record and must remain unexecuted. The token is then deleted.

   `--runtime` implies `--controllers`. Take a rollback snapshot of the lab VMs
   first. After the protocol checks, the verifier stops its recovered controllers
   and removes their fixture Pod before connecting a real kubelet. Its separate
   containerd and kubelet use private roots and sockets; original runtime state,
   sockets, configuration and Kubernetes credentials are masked in private mount
   namespaces. Effective containerd socket configuration is checked before startup.
   Native services are capped at 192/256 MiB, and the dedicated Pod cgroup at
   128 MiB; this phase requires another 640 MiB available. The cached pause image
   is imported offline. Only one explicitly assigned, unprivileged HostNetwork
   Pod may run inside the disconnected network namespace. This does not exercise
   production Cilium or ordinary Pod networking.

4. Inspect the nonsensitive `verification.json` result. Commands and server logs
   stay in the private work directory. The verifier stops its own containers and
   removes its network namespace on normal completion, errors and handled
   termination. After an unhandled host/process failure, inspect named
   `etcd-recovery-*` containers and `homelab-etcd-recovery` networking before retrying;
   do not delete unrelated lab CRI containers or CNI namespaces. Runtime mode also
   stops its transient `etcd-recovery-runtime` and `etcd-recovery-kubelet` services,
   removes `/sys/fs/cgroup/etcd-recovery-pods`, and checks that the original lab CRI
   socket is unchanged. Inspect these too after an interrupted drill.
5. Preserve only needed verification evidence, then remove the temporary input
   and work directories, downloaded working copies, and generated client keys.
   Confirm the original lab and production nodes remain Ready.

| Check | Verified result |
|-------|-----------------|
| Offsite bundle | `recovery-20260922-202350.json` and its snapshot, PKI and host configuration archives, obtained with HCP-exported S3 credentials; component inputs prepared without querying production |
| Snapshot SHA-256 | `26e387d147b7db5cc0cafcc0b29fe61450921ecd1abdb0ca07d36eaaf1b1a12e` |
| Integrity and revision | Snapshot hash checked; revision `167190232` restored as `1167190232`; reads at the old revision rejected as compacted |
| PKI and API | Original TLS material accepted; authenticated `/readyz` succeeded; anonymous Secret access denied |
| Recovered objects | API and etcd counts matched: 19 namespaces, 3 node records, 64 deployments and 72 Secrets |
| Controllers | Original controller identities renewed both leader leases; Deployment produced a ReplicaSet and Pod; scheduler bound the Pod to the fixture Node |
| Bootstrap | Bootstrap token authenticated; CSR automatically approved/signed; issued node certificate registered its Node and was denied unrelated Secret listing |
| Real kubelet/runtime | Issued node certificate connected a real kubelet; Node Ready and lease renewal verified; one inert pause container Running/Ready in a separate CRI, dedicated cgroup and verified disconnected network namespace |
| Isolation and cleanup | Loopback-only networking; recovered controllers stopped before kubelet startup; temporary containers, services, cgroup, namespace, restored data and copied/generated credentials removed; original lab runtime socket preserved |

The verifier and the drills below predate Secret encryption. They give the recovered
API server no route to AWS KMS, so on a snapshot with encrypted Secrets the API
never reports ready and Secrets cannot be read. [ADR-037](../decisions/037-disposable-recovery-drills.md)
replaces them with drills that follow this runbook on disposable clusters, and the
[control-plane drill](recovery-drills.md#control-plane-drill) proves decryption.

This proves offsite datastore and API recovery using the backed-up PKI and host
configuration, without fetching component configuration from production. Node
records in the restored API are historical objects, not recovered running nodes.
The controller, bootstrap-protocol and real kubelet/runtime checks passed. The
latter used the existing lab machine and a cached image with HostNetwork confined
to the disconnected namespace. A [fresh-machine static control-plane boot and reboot](restore-lab.md#native-control-plane-recovery-drill)
also passed with standalone kubelet.
The subsequent [two-node recovery drill](restore-lab.md#node-and-cilium-recovery-drill)
verified normal node registration and production Cilium networking after
quarantining executable records in the recovered copy. The [combined drill](restore-lab.md#combined-machine-and-application-recovery-drill)
then restored offsite qBittorrent configuration/resume state on fresh machines and
passed application/network checks through both node reboots. Payload/VPN and
remaining application recovery stay separate.

## Single Node Failure

Inspect the Terraform plan and the failed VM before replacement; restarting Terraform does not automatically identify every guest failure. Re-provision only the failed worker and rejoin using Ansible with `--limit <worker-name>`. The worker role obtains a short-lived join token from the surviving control plane and revokes it after the join attempt. The [lab worker replacement procedure](restore-lab.md#worker-replacement-drill) covers the required data checkpoint and VM-specific permission restoration. Local-path PVCs remain tied to their original node/data directory; they do not migrate with rescheduled pods. Recover application data from dumps or surviving node disks before bringing those workloads online. A control-plane loss needs one of the recovery paths above.

## NAS Failure

NFS-backed workloads may hang on I/O or volume mounts. Garage's object data is also affected. Vault uses local Raft storage and direct S3 snapshots. Restore exports and permissions before restarting dependent pods; mass deletion just recreates the same mount failures. Offsite recovery still needs replacement writable storage. The large media/download share is excluded from Velero and requires an independent NAS backup or re-acquisition strategy.

## Vault KMS Credential Loss

If the KMS key exists, replace the IAM credentials in `vault-aws-kms` using the protected-file procedure above, then restart Vault and verify auto-unseal. Preserve the key ID. A Velero copy of encrypted Vault data is unusable without its original KMS key; recovery keys do not replace that key. Cancel a pending KMS deletion before its deadline. See [Vault auto-unseal recovery](https://developer.hashicorp.com/vault/docs/concepts/seal).

## etcd Encryption Key or Credential Loss

If the IAM access key is lost or leaked, replace it with `terraform apply -replace=aws_iam_access_key.etcd_encryption` in `terraform/aws`, put the new values in the Ansible vault as `vault_k8s_kms_access_key_id` and `vault_k8s_kms_secret_access_key`, and run `make k8s-control-plane` straight away. The plugin restarts when the access key changes. Between the old key's deletion and the plugin restart, Secret writes stop after about three minutes; reads continue.

A disabled key fails the plugin's status check within a minute and raises `KubeAPIServerNotReady`; re-enable it in AWS. Cancel a pending deletion before its 30-day deadline. If the key is deleted, no etcd snapshot's Secrets can be decrypted again: rebuild the cluster and restore Secrets from Velero backups, Vault and External Secrets instead.

## Full Vault Data Loss

If no usable Vault data copy remains, provision an empty Vault with a working seal, run `make vault-init`, and store the new recovery material outside the cluster. Recreate each secret from protected sources using the repository's examples as the required structure; examples are not copies of real values. Reconfigure ESO, rotate dependent credentials as needed, and validate consumers individually.

## Coverage Limits

Velero captures Kubernetes Secret objects in included namespaces unless excluded; the earlier claim that etcd-only Secrets are universally omitted was incorrect. Backup access must be treated as credential access.

EmptyDir/container filesystems and the excluded media share are not protected. HostPath/local-path PVC data needs the separate SQLite/native-archive path. Prometheus local TSDB history has no such dump. SQLite dumps are not full application-directory backups: settings files, plugins, artwork, and other non-database data may need recreation. Live NFS database copies require a proven consistent recovery process. Vault uses native Raft snapshots; PostgreSQL recovery uses logical dumps. See the roadmap for the restore-drill and application-consistency work still outstanding.
