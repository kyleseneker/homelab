# ADR-036: Encrypt Secrets in etcd with AWS KMS

## Status

Accepted

## Context

The API server writes Secrets to etcd unencrypted unless it starts with an encryption configuration, and this cluster has none ([ADR-001](001-kubeadm-cluster-bootstrap.md)). The nightly etcd backup copies the database to NFS and to the offsite bucket, so anyone who can read the backup storage can read every Secret in the cluster. Some of those Secrets never pass through Vault, such as the credentials created by hand during bootstrap.

With `--encryption-provider-config`, the API server encrypts the chosen resources before writing them to etcd ([encrypting data at rest](https://kubernetes.io/docs/tasks/administer-cluster/encrypt-data/)). The providers differ in where the key lives:

- `aescbc`, `aesgcm` and `secretbox` keep the key in the configuration file on the control-plane node. The documentation says a local key protects against an etcd compromise but not a host compromise. It advises against `aescbc` because of padding-oracle attacks, and against `aesgcm` without automated rotation.
- A KMS v2 provider wraps the data keys with a key held by an external KMS, reached through a plugin on the control-plane node over a Unix socket ([KMS provider](https://kubernetes.io/docs/tasks/administer-cluster/kms-provider/)). KMS v1 is deprecated and disabled by default.

Managed platforms take the KMS route. EKS envelope encrypts all Kubernetes API data with KMS v2 by default ([EKS](https://docs.aws.amazon.com/eks/latest/userguide/envelope-encryption.html)), and GKE encrypts Secrets with Cloud KMS keys at the application layer ([GKE](https://cloud.google.com/kubernetes-engine/docs/how-to/encrypting-secrets)). The CIS Kubernetes Benchmark checks that the API server has an encryption provider configured.

The backup limits where key material can live. The etcd backup Job mounts all of `/etc/kubernetes` read-only, and its control-plane archive restores the API server's static pod manifest and kubeadm configuration. A key must stay out of what that Job can read, and a restored control plane must still be able to decrypt.

Velero is a separate path. It reads Secrets through the API, which decrypts them, so encryption in etcd does not change what Velero backups hold.

## Decision

Encrypt Secrets with a KMS v2 provider backed by AWS KMS, using the Kubernetes project's [aws-encryption-provider](https://github.com/kubernetes-sigs/aws-encryption-provider).

### Key and credentials

- A dedicated customer-managed key in `terraform/aws`, separate from the Vault unseal key, with automatic rotation, a deletion window and `prevent_destroy`.
- A dedicated IAM user allowed only `kms:Encrypt` and `kms:Decrypt` on that key, the two calls the plugin makes. Its access key lives in the Ansible vault, and the control-plane role writes it to a root-only file outside `/etc/kubernetes` that the plugin mounts read-only. Neither the etcd backup nor Velero can read it.
- Recovery needs no escrowed key material. The key stays in AWS, and a lost access key is replaced from Terraform.

### Plugin

- The plugin runs as a static pod in `kube-system` on the control-plane node, on the host network with its health port moved off the default. It listens on a socket in a host directory that the API server also mounts.
- Upstream publishes neither releases nor images. A separate repository, [aws-encryption-provider-image](https://github.com/kyleseneker/aws-encryption-provider-image), builds the image from a pinned upstream commit and publishes it to GHCR. The static pod pins it by digest, and Renovate proposes new upstream commits there and new digests here.
- The static pod manifest holds no credentials and goes into the control-plane archive, so a restore recreates it.

### API server

- An `EncryptionConfiguration` encrypts `secrets` with the `kms` provider at `apiVersion: v2`. It references only the socket, so it lives under `/etc/kubernetes` and goes into the control-plane archive.
- The `--encryption-provider-config` flag and the volumes for the configuration and the socket go into the kubeadm `ClusterConfiguration`, in both the Ansible template and the copy kubeadm stores in the cluster, so `kubeadm upgrade` keeps them.

### Rollout

1. Rehearse every step in the restore lab.
2. Start the plugin and confirm it reaches KMS.
3. List `kms` first and `identity` second, so new writes are encrypted and existing plaintext stays readable, then restart the API server.
4. Rewrite every Secret through the API, and check in etcd that each value carries the `k8s:enc:kms:v2:` prefix.
5. Remove `identity` so the API server no longer accepts plaintext Secrets, and restart it.
6. In the restore lab, restore an etcd snapshot taken after the rewrite with the plugin and the production key, and read Secrets through the recovered API.

### Verification

- The nightly etcd restore test gains a fence: every value under `/registry/secrets/` in the restored snapshot must carry the KMS v2 prefix. A plaintext Secret fails the run.
- An alert fires when the API server's KMS health check fails or its KMS calls return errors.
- The control-plane recovery drill ([ADR-037](037-disposable-recovery-drills.md)) restores the plugin, its image and its credentials, and reads a production snapshot's Secrets back through the API.

## Alternatives Considered

- **A local `secretbox` key**: Built into the API server, with no plugin and no runtime dependency. Kept outside `/etc/kubernetes` and out of the backups, the key must be escrowed outside the cluster, and losing every copy makes the Secrets in every snapshot unreadable. A leaked key decrypts every snapshot taken under it, including noncurrent versions in the versioned bucket, and nothing records its use. Rotation means adding a key, restarting, rewriting every Secret and removing the old key, all by hand.
- **Vault's transit engine through a KMS plugin**: Vault runs in this cluster, so the API server would depend on a workload it schedules itself, and an etcd restore would need Vault running before the API server could read any Secret.
- **Encrypting the backup files instead**: The etcd backup could encrypt each artifact to a public key whose private half stays offline. That covers the copies but leaves etcd's own data and the API server unchanged, and the nightly restore test would need the private key inside the cluster.
- **IAM Roles Anywhere instead of an access key**: Short-lived credentials from an X.509 certificate replace the long-lived access key. It needs a trust-anchor CA and a signing helper on the node, and the certificate's private key sits on the node like the access key would. Every other AWS credential in the homelab is an IAM user's access key, so a move to Roles Anywhere belongs to all of them at once.
- **Leaving etcd unencrypted**: Relies on S3 server-side encryption and on access controls for the NFS share and the bucket. Server-side encryption protects against loss of AWS's disks, not against anyone holding a backup credential.

## Rationale

- **Production pattern**: KMS v2 envelope encryption is what EKS and GKE use, and what the Kubernetes documentation recommends over local keys.
- **No key on disk**: The node holds only a credential that can call KMS. Disabling the key or deleting the access key stops all decryption at once, and CloudTrail records every call.
- **Nothing to escrow**: The key lives in AWS behind the same guards as the Vault unseal key, so recovery needs only the AWS account access that Vault recovery already depends on.
- **A broken key shows up at once**: The plugin checks the key with KMS every minute and fails its status when the key is disabled or deleted, so production alerts long before a restore needs the key. A lost copy of a local key stays unnoticed until the day it is needed.
- **Same shape as Vault**: Vault already auto-unseals with AWS KMS through a dedicated IAM user from `terraform/aws`.

## Consequences

- The API server needs AWS when it starts. After a restart without AWS it serves every other resource but cannot read or write Secrets, and reports not ready until the plugin reaches KMS. The KMS check is not part of liveness, so the kubelet does not restart it. A control-plane reboot during an internet outage leaves Secrets unavailable until the outage ends.
- About three minutes after the plugin turns unhealthy, the API server rejects new Secret writes until it recovers. Reads continue. Short drops, such as the router's firmware updates, stay inside that window.
- The homelab builds and patches a container image for the first time, and the image must be pullable when the control-plane node boots.
- An etcd restore needs the plugin and a working credential for the production key before the API server can serve Secrets. The disaster recovery runbook, the recovery helpers and the recovery drills gain that step.
- The nightly etcd restore test proves each snapshot is encrypted, not that it decrypts. Decryption is proven by the control-plane recovery drill.
- Velero backups still hold the Secrets of the namespaces they include, decrypted. Encryption in etcd covers the etcd snapshots only.
- The provider's name is written into every stored value and cannot change without rewriting every Secret again.
- KMS adds a small monthly charge for the key and its requests.
