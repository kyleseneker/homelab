# Backup & Restore

This runbook covers Velero backup and restore commands, and restoring the data that a Velero restore alone does not bring back. [Velero](../infrastructure/velero.md) and [Backups](../architecture/backups.md) describe the schedules, storage locations and what each backup covers. The nightly [restore test](../infrastructure/restore-test.md) proves the backups restore. Use this page for a real restore, and [Disaster Recovery](disaster-recovery.md) for a rebuild.

## Automated Backup Schedules

The Velero schedules are listed on the [Velero page](../infrastructure/velero.md#backup-schedules); times are UTC. The offsite schedule copies a chosen set of namespaces to S3. It leaves out `backups` and `garage` so local archives are not copied again. Velero skips `proxmox-lvm` volumes, so those applications come back from the dumps described below. Vault and etcd have their own jobs that upload straight to S3.

## Manual Backup

### Creating a Backup

```bash
make k8s-backup
```

This backs up every namespace except `kube-system` and `kube-public`, with volume data, so it also copies Garage's own data into Garage. Prefer a narrower backup:

```bash
velero --namespace backups backup create manual-media-$(date +%Y%m%d-%H%M%S) \
  --include-namespaces media \
  --default-volumes-to-fs-backup \
  --ttl 168h
```

The make targets run `velero` without `--namespace`. Run `velero client config set namespace=backups` once, or they look for Velero in the `velero` namespace.

### Checking Backup Status

```bash
make k8s-backup-status
```

Or use the Velero CLI directly for more detail:

```bash
velero --namespace backups backup get
velero --namespace backups backup describe <backup-name> --details
velero --namespace backups backup logs <backup-name>
velero --namespace backups schedule get
velero --namespace backups backup-location get
```

A backup can report `Completed` after skipping volumes it could not read, because Velero records those as warnings. Read the warnings in `describe --details`.

## Restoring from Backup

### Full Restore

1. List available backups:

    ```bash
    make k8s-restore
    ```

    Or:

    ```bash
    velero --namespace backups backup get
    ```

2. Create a restore from the desired backup:

    ```bash
    velero --namespace backups restore create --from-backup <backup-name>
    ```

3. Monitor the restore progress:

    ```bash
    velero --namespace backups restore get
    velero --namespace backups restore describe <restore-name> --details
    velero --namespace backups restore logs <restore-name>
    ```

4. Verify pods are running after the restore completes:

    ```bash
    kubectl get pods -n media
    kubectl get pods -n monitoring
    ```

!!! warning
    A restore does not delete existing resources. If restoring into a cluster that already has running workloads, existing resources that conflict with the backup will be skipped. For a clean restore, use a freshly rebuilt cluster.

### Partial Restore

Restore only specific namespaces:

```bash
velero --namespace backups restore create --from-backup <backup-name> --include-namespaces media
```

Restore only volumes and the pods that mount them:

```bash
velero --namespace backups restore create --from-backup <backup-name> \
  --include-namespaces media \
  --include-resources pods,persistentvolumeclaims,persistentvolumes
```

!!! warning "Restoring volume data"
    Velero restores a volume's files through the pod that mounted it. A restore that leaves out `pods` or `persistentvolumes` recreates the claims empty. A restored claim also keeps its old `volumeName`, so restoring next to the live claim needs a namespace mapping (`--namespace-mappings media:<scratch>`) and a resource modifier (`--resource-modifier-configmap`) that clears the binding. The restore test's `restore-test-modifiers` ConfigMap shows the patch.

## Troubleshooting Backups

### Backup Stuck in InProgress

A backup that remains in `InProgress` for longer than expected may indicate an issue with the Velero server or node agent.

```bash
# Check Velero server logs
kubectl logs -n backups -l name=velero

# Check for errors in the backup description
velero --namespace backups backup describe <backup-name> --details
```

### Node Agent Issues

The node-agent DaemonSet handles file-system-level PVC backups. If PVC data is not being backed up:

```bash
# Verify node-agent pods are running on all nodes
kubectl get pods -n backups -l name=node-agent -o wide

# Check node-agent logs
kubectl logs -n backups -l name=node-agent
```

### S3/Garage Connectivity

If backups fail with storage-related errors, verify Garage is running and accessible:

```bash
# Check the Garage pod
kubectl get pods -n garage -l app.kubernetes.io/name=garage

# Check Garage logs
kubectl logs -n garage deploy/garage

# Verify all BackupStorageLocations are available
velero --namespace backups backup-location get
```

A `BackupStorageLocation` in `Unavailable` status indicates that Velero cannot reach the storage endpoint. Check the service, credentials, and network connectivity.

### Offsite (AWS S3) Connectivity

If the `offsite` BackupStorageLocation shows `Unavailable`:

1. Verify the `velero-offsite-credentials` Secret exists and is synced:

    ```bash
    kubectl get externalsecret -n backups velero-offsite-credentials
    ```

2. Verify the Cilium network policy allows egress on port 443:

    ```bash
    kubectl get ciliumnetworkpolicy -n backups backups-egress -o yaml
    ```

3. Read the location's error in the Velero server log:

    ```bash
    kubectl logs -n backups -l name=velero --tail=200
    ```

### Backup Contains No PVC Data

If a restore completes but PVC data is missing:

1. Verify the backup included volume data: `velero --namespace backups backup describe <backup-name> --details`
2. Check that a running pod mounted the volume when the backup ran. Velero reads only mounted volumes, which is why each dump volume has a holder Deployment.
3. Confirm that node-agent pods were running and healthy at the time of the backup.
4. `proxmox-lvm` volumes never carry data in a Velero backup. Restore those applications from their dumps.

## Restoring Application Databases

The media applications and Uptime Kuma keep their databases on `proxmox-lvm` volumes, which Velero skips. Nightly jobs dump them onto NFS volumes that Velero does back up: `config-backups` in `media` ([Config Backup](../apps/config-backup.md)) and `uptime-kuma-backups` in `monitoring`. Each application's directory in the dump volume mirrors the paths in its config volume. The dumps hold the databases, Jellyfin's and Seerr's settings files and Tdarr's native archive, not whole config directories.

Take the dump from one of these:

- The live dump volume, if the NAS survived. It holds the latest night's dumps.
- A Velero backup, restored into a scratch namespace as in [Partial Restore](#partial-restore). [Running the restore test by hand](../infrastructure/restore-test.md#running-by-hand) with `KEEP_SANDBOX` leaves the newest daily backup's dump volumes in `restore-sandbox`.
- The offsite copy, read [without Velero](#reading-offsite-backups-without-velero) with `--namespace media` or `--namespace monitoring`.

Then restore it:

1. Pause the application's Argo CD Application; the ApplicationSet preserves the annotation. Let a sync already in progress finish, then stop the writer:

    ```bash
    kubectl -n argocd annotate application <app> argocd.argoproj.io/skip-reconcile=true
    kubectl -n <namespace> scale deployment <app> --replicas=0
    ```

2. Check the dump with `PRAGMA integrity_check`. Open it as `file:<path>?mode=ro&immutable=1`, as the restore test does, so the check writes nothing beside it. The dump's modification time is the recovery point.
3. In a temporary pod that mounts the application's config claim, move the current database and its `-wal` and `-shm` files into a rollback directory. A restored database must never sit next to old WAL or SHM files. Copy the application's dump directory over the volume and give the files the application's owner: 977:988 for the media applications, 1000:1000 for Uptime Kuma.

    A pod cannot mount a claim from another namespace. When the dump is in `restore-sandbox`, run a second temporary pod there that mounts the dump volume read-only, and stream the files across. Run both pods as the application's owner, so the files land with it:

    ```bash
    kubectl -n restore-sandbox exec <reader> -- tar -C /backup/<app> -cf - . \
      | kubectl -n <namespace> exec -i <writer> -- tar -C /config -xf -
    ```

4. Delete the temporary pod and remove the annotation, so Argo CD scales the application back up. Check login, representative records and API credentials. Keep the rollback copy until the application is validated.

The dumps leave out the rest of each config directory:

- Sonarr, Radarr and Prowlarr keep their API key in `config.xml`, and Bazarr in `config/config.yaml`. If the config volume was lost, each writes a new key on first start. Run `make media-keys-adopt` with `VAULT_TOKEN` exported, so Vault and the applications that call them get the new keys.
- Arrchitect reapplies everything declared in `k8s/clusters/homelabk8s01/apps/media/media-config`, and Recyclarr recreates quality profiles and custom formats. Settings that neither declares come back only with the database.
- A profile that Recyclarr recreates gets a new ID. Arrchitect resolves profiles by name, so nothing should reuse an old numeric ID.
- Prowlarr builds its indexer list from definitions it downloads at startup. Indexers work only once it reaches its definitions server.

## Tdarr Native Archive Recovery

Tdarr restores offline. Stop the server and unpack its native archive into the data directory. The archive holds `DB2` and `Plugins`; database dumps alone do not recover the plugins. The config-backup job keeps the newest archive as `tdarr/latest.zip` in the dump volume.

1. Get `tdarr/latest.zip` as above. Check its CRCs with `python3 -m zipfile -t latest.zip`, and reject members with absolute paths, `..` or symlinks.
2. Pause the `tdarr` Application and scale Tdarr to zero.
3. In a temporary pod that mounts `tdarr-config`, move the `Tdarr/` directory aside and extract the archive into a new `Tdarr/`. Check `Tdarr/DB2/SQL/database.db` with `PRAGMA integrity_check`. The archive's `SQL_backup_preop` directory is an old rollback copy, not the active database.
4. Resume the Application. Check flows, libraries and plugins before letting workers process media.

## qBittorrent Configuration and Resume Recovery

The `downloads-qbit-config` volume holds qBittorrent's settings, categories and `BT_backup` torrent and resume records. It sits on NFS, so Velero backs it up directly. The download payload on `media-data` has no backup, and restored torrents report `missingFiles` until their files are back at the same paths.

1. Pause the `downloads` Application and scale it to zero.
2. Restore the volume's files with Velero ([Partial Restore](#partial-restore)), or read them from the offsite copy [without Velero](#reading-offsite-backups-without-velero).
3. Check that each `.torrent` in `BT_backup` has its matching `.fastresume`. Keep torrent names, tracker URLs and credentials out of logs.
4. Resume the Application. qBittorrent shares its pod with the Gluetun VPN sidecar ([ADR-009](../decisions/009-gluetun-vpn-sidecar.md)), and Arrchitect reapplies the declared preferences and categories.

qBittorrent's Host header check includes the port. Through a port-forward from a different local port, API clients must send `Host: 127.0.0.1:8080`, or forward local port 8080.

## Reading Offsite Backups Without Velero

`scripts/restore-kopia-offsite.py` reads one volume snapshot from the offsite Kopia repositories. It needs no cluster, Velero, Garage or NAS. It needs three inputs:

- The HCP credential export from [Disaster Recovery](disaster-recovery.md#recover-aws-credentials-from-hcp-terraform). The script reads the bucket and region from it and refuses any other credential source.
- The Kopia repository password, from Secret `backups/velero-repo-credentials`, key `repository-password`. No Velero schedule includes `backups`, so the Secret exists only in the cluster and its etcd snapshots. Read it from production. Without production, recover a control plane by [Lost Control-Plane Node](disaster-recovery.md#lost-control-plane-node) and read it there with `--kubeconfig /etc/kubernetes/admin.conf`:

    ```bash
    (umask 077; kubectl -n backups get secret velero-repo-credentials \
      -o jsonpath='{.data.repository-password}' | base64 -d > .lab/kopia-password)
    ```

    The [control-plane drill](recovery-drills.md#control-plane-drill) recovers such a control plane on a drill machine.

- A checksum-verified Kopia binary at `.lab/bin/kopia`, or another path passed with `--kopia`.

The snapshot ID is in the volume's PodVolumeBackup, on any cluster whose Velero has synced that backup:

```bash
kubectl -n backups get podvolumebackups -l velero.io/backup-name=<backup-name> \
  -o custom-columns=POD:.spec.pod.name,VOLUME:.spec.volume,SNAPSHOT:.status.snapshotID
```

Retrieve it into a new directory:

```bash
python3 scripts/restore-kopia-offsite.py \
  --credentials-dir .lab/recovery-credentials \
  --password-file .lab/kopia-password \
  --namespace media --snapshot <snapshot-id> \
  --output .lab/volume-recovery/<name>
```

`--namespace` is the namespace of the backed-up pod, which names its repository under `velero/kopia/`. The snapshot may name a subdirectory, such as `<snapshot-id>/sonarr`. The script connects read-only with Velero's repository identity, so it takes no maintenance ownership. It ignores ambient AWS and Kopia settings, keeps credentials out of command arguments and output, and removes its connection state afterwards. The files land in `source/` beside a `retrieval.json` record. The output directory must not exist, so a failed run needs a new one. Retrieving a dump takes a few seconds.

Delete the password file, the credential export and the retrieved copies once the restore is validated.

## Authentik PostgreSQL Recovery

The [`authentik-backup` job](../infrastructure/authentik.md#recovery-and-backups) writes a custom-format `pg_dump` archive, `authentik.dump`, and its `completed-at` time to the `authentik-backups` volume each night. Restore it with `pg_restore` into an empty database. Velero also captures the raw PostgreSQL volume, but a live copy of those files is not a consistent database.

Keep `AUTHENTIK_SECRET_KEY` and the bootstrap credentials available outside the cluster. The dump holds application data, not PostgreSQL roles. With `--no-owner --no-acl` the restored objects belong to the role that runs the restore, so that role must exist first.

Authentik migrates a database only from the previous release. Restore a dump into the release that wrote it or the next one. For a larger gap, use a newer dump.

1. Get `authentik.dump` and `completed-at` from the live `authentik-backups` volume, a Velero backup, or the offsite copy with `--namespace auth`.
2. Pause the `authentik` Application and scale `authentik-server` and `authentik-worker` to zero.
3. Keep the current database by renaming it aside or dumping it, then create an empty `authentik` database owned by `authentik`. Never restore over a populated database.
4. Restore in one transaction, so a failed statement leaves the database empty:

    ```bash
    kubectl -n auth exec -i authentik-postgresql-0 -- \
      pg_restore --exit-on-error --single-transaction --no-owner --no-acl \
        -U authentik -d authentik < authentik.dump
    ```

5. Resume the Application. The worker applies pending migrations at startup. Check administrator login, the OIDC providers and the outposts before reopening integrations. The dump holds sensitive identity data; do not print rows or tokens.

## Vault Snapshots

The [snapshot job](../infrastructure/vault.md#backup) uploads a native Raft snapshot to `s3://velero-offsite-homelab/vault-raft-snapshots/` every night. The [restore test](../infrastructure/restore-test.md#vault) restores the newest one each month. Velero holds no copy of Vault's data, and Vault runs a single Raft voter, so losing its node or volume means restoring a snapshot.

### Restore a Native S3 Snapshot

A restore needs the original KMS key, credentials that can use it, and Vault's original administrative token. It needs nothing from Kubernetes, Velero, Garage or the NAS.

1. [Export the AWS credentials](disaster-recovery.md#recover-aws-credentials-from-hcp-terraform). Download the chosen snapshot and compare its SHA-256 with the `sha256` value in the object's metadata, which `get-object` prints. Keep the file private.

    ```bash
    (umask 077; AWS_SHARED_CREDENTIALS_FILE=.lab/recovery-credentials/velero-offsite.credentials \
      AWS_DEFAULT_REGION=us-east-1 aws s3api get-object --bucket velero-offsite-homelab \
      --key vault-raft-snapshots/vault-<timestamp>.snap .lab/vault.snap)
    sha256sum .lab/vault.snap
    ```

2. Bring up Vault on a new, empty Raft volume with the original KMS key in `vault-aws-kms`. In a rebuild this is production's Vault from Git on a fresh `vault-raft-data` claim. Preserve any surviving data before replacing it.
3. Initialize only this empty target, then restore into it with the temporary root token. `scripts/with-vault.sh` runs a command against a port-forward to `vault-0`:

    ```bash
    umask 077
    scripts/with-vault.sh vault operator init -recovery-shares=1 -recovery-threshold=1 \
      -format=json > .lab/vault-temporary-init.json
    export VAULT_TOKEN="$(jq -r .root_token .lab/vault-temporary-init.json)"
    scripts/with-vault.sh vault operator raft snapshot restore .lab/vault.snap
    ```

    With the original KMS key the restore needs no `-force`.

4. The restore finishes in the background. Poll `scripts/with-vault.sh vault status` until it shows the original cluster ID and reports unsealed; an early answer can still describe the temporary cluster. Set `VAULT_TOKEN` to the original administrative token, compare a few secrets privately, and delete `.lab/vault-temporary-init.json`.
5. Reconnect Kubernetes auth for this cluster before ESO relies on it. Run `make vault-init` with `VAULT_TOKEN` set to the original administrative token. On an initialized Vault it skips initialization and rewrites the Kubernetes auth configuration and the ESO policy and role. Run it only once the original cluster ID shows, since it initializes any Vault that reports uninitialized. Then rerun `scripts/vault-snapshot-auth.sh` and `scripts/vault-restore-test-auth.sh`, and check that `ClusterSecretStore/vault-backend` and the ExternalSecrets report Ready.

## etcd Snapshots

Velero works through the Kubernetes API and cannot back up or restore etcd. The [etcd backup](../infrastructure/etcd-backup.md) job writes a complete recovery set every night, to NFS and to S3, and the [restore test](../infrastructure/restore-test.md#etcd) restores the newest set into a scratch etcd.

### Checking etcd Backup Status

```bash
kubectl get cronjob -n backups etcd-backup
kubectl get jobs -n backups -l app.kubernetes.io/name=etcd-backup --sort-by=.status.startTime
```

### Manual etcd Snapshot

To trigger an immediate backup:

```bash
kubectl create job -n backups etcd-backup-manual --from=cronjob/etcd-backup
```

### Restoring from etcd Snapshot

Follow the [etcd restore procedure](disaster-recovery.md#etcd-restore-control-plane-corruption). A failed API server cannot provide `kubectl cp`, so retrieve the recovery set directly from the NAS or S3.
