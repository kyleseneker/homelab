# etcd Backup

Velero backs up Kubernetes API resources, not etcd itself. This CronJob takes a nightly etcd snapshot, matching PKI and control-plane host configuration. It writes a checksummed recovery set to NFS and publishes it to S3 only after downloading and verifying every artifact.

## Details

| Field | Value |
|-------|-------|
| Type | CronJob (`sourceType: git`) |
| Namespace | `backups` |
| Schedule | `0 2 * * *` (02:00 UTC daily) |
| Concurrency | `Forbid` |
| Local target | `etcd-snapshots` PVC (`nfs-client`, 1Gi) |
| Offsite target | `s3://velero-offsite-homelab/etcd-snapshots/` |
| Retention | Seven completed sets |
| Deadline | 15 minutes per Job |
| Images | `registry.k8s.io/etcd:3.6.6-0` for the snapshot, `amazon/aws-cli:2.44.11` for prepare and upload |
| Credentials | `etcd-backup-credentials` (ExternalSecret, `infrastructure/etcd-backup`) |

## How It Works

The job runs three containers in sequence, pinned to the control-plane node with a matching toleration:

1. **`snapshot`** runs `etcdctl snapshot save` against the host IP on port 2379 with
   the kubeadm PKI mounted read-only. It writes into a per-Pod working volume, so
   concurrent manual Jobs and retries stay separate.
2. **`prepare`** creates three artifacts with one timestamp: `snapshot-*.db`,
   `pki-*.tar.gz` and `control-plane-*.tar.gz`. The configuration archive holds
   the four static-pod manifests, the controller-manager and scheduler kubeconfigs,
   the kubeadm configuration, the audit policy, the kubelet configuration and flags,
   the containerd configuration, the hostname and the OS release. It also holds the
   encryption configuration and the KMS plugin's static-pod manifest
   ([ADR-036](../decisions/036-etcd-secret-encryption.md)). The plugin's AWS
   credentials stay out of it. Host inputs are mounted read-only.
   The archive includes controller client credentials, so protect it like the PKI.
   A `recovery-*.json` manifest records each artifact's size and SHA-256.
3. **`upload-offsite`** reads only this Pod's prepared set, checks the local hashes,
   uploads each artifact without replacing an existing key and downloads it again to
   verify its bytes. A retry may reuse an existing object only if it matches.
   The completion manifest is uploaded and verified last. A failed read-back never
   publishes that marker or starts offsite pruning.

Snapshot and archive files are mode 0640 in group 1000, so the non-root uploader
can read them. The snapshot image is the etcd that kubeadm 1.35.10 runs, and Renovate
leaves it alone so it moves with Kubernetes upgrades. The prepare and upload helper
uses the Python already in the AWS CLI image. A generated ConfigMap delivers the
helper, so its hash is part of the next Job's Pod specification.

Retention follows completion manifests and keeps seven full sets. Older artifacts
become eligible for deletion only once seven completed sets exist, so unfinished
newer uploads never displace a good recovery point. These are current-object
deletions in a versioned bucket. The bucket lifecycle controls noncurrent versions.

!!! warning "The S3 prefix matters to Velero"
    These artifacts share a bucket with Velero's offsite backup storage location. Velero refuses a bucket containing unknown top-level directories, which is why the offsite BSL is configured with a `velero` prefix. Do not remove that prefix or move these snapshots to the bucket root.

## Failure Modes

The job is pinned to the control-plane node. If that node is unavailable, the Pod cannot run and the Job reaches its 15-minute deadline. `EtcdBackupStale` detects the absence of a recent successful Job, including when the control plane cannot create scheduled Jobs. A failed upload or read-back leaves the previous completed recovery sets available for restore. The alerts are listed in [Alerting](alerting.md#backup-health).

## Restore

The [restore test](restore-test.md#etcd) restores the newest set into a single-member etcd every night. The procedure is in [Disaster Recovery &rarr; etcd Restore](../runbooks/disaster-recovery.md#etcd-restore-control-plane-corruption), and the [control-plane drill](../runbooks/recovery-drills.md) rehearses it on a disposable machine. The pinned `registry.k8s.io/etcd:3.6.6-0` image ships both `etcdctl` and `etcdutl`. Restores use `etcdutl snapshot restore`, which supports revision bump and compaction. Revalidate the image and tooling together during upgrades.

For machine-loss recovery, download the completion manifest and all three named
artifacts into a private directory with independently recovered S3 credentials.
Prepare the inputs locally with Python and PyYAML:

```bash
python3 scripts/prepare-etcd-recovery.py \
  --manifest /secure/etcd-backup/recovery-YYYYMMDD-HHMMSS.json \
  --output /secure/etcd-recovery-input
```

The helper rejects mismatched hashes, unsafe archive paths and existing output
folders. It derives the component images and arguments and the audit policy from the
backed-up files, without querying a surviving control plane. The original host
configuration stays under the output's `control-plane/` directory for review. The
helper does not install it or start services.

## Upstream Documentation

<https://etcd.io/docs/latest/op-guide/recovery/>
