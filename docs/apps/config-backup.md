# Config Backup

Nightly CronJobs stage SQLite dumps for six apps, Jellyfin's and Seerr's settings files and Tdarr's native archive onto NFS, where Velero picks them up. They do not copy every application file.

## Details

| Property | Value |
|----------|-------|
| Type | CronJobs + holder Deployment (`sourceType: git`) |
| Namespace | `media` |
| Argo CD app | `config-backup` |
| Image | `python:3.15-alpine` |
| Target PVC | `config-backups` (`nfs-client`, 2Gi) |
| Schedules | Staggered, 01:30--01:36 UTC daily |

## Why It Exists

The seven database-backed media config PVCs live on `proxmox-lvm` volumes, which Velero's [volume policy](../infrastructure/velero.md#volume-backup) skips, so Velero captures them with no data. [Backups](../architecture/backups.md) explains the gap.

A byte copy of a live WAL-mode SQLite database is not guaranteed consistent. Each job uses SQLite's online backup API instead, which takes a consistent snapshot of a database in use.

## What Gets Backed Up

| App | Schedule | Method |
|-----|----------|--------|
| Bazarr | `30 1 * * *` | SQLite online backup |
| Jellyfin | `31 1 * * *` | SQLite online backup and settings files |
| Prowlarr | `32 1 * * *` | SQLite online backup |
| Radarr | `33 1 * * *` | SQLite online backup |
| Seerr | `34 1 * * *` | SQLite online backup and `settings.json` |
| Sonarr | `35 1 * * *` | SQLite online backup |
| Tdarr | `36 1 * * *` | Tdarr's own native archive |

Each job mounts its app's config volume, which attaches to one node at a time, so a required pod affinity on `app.kubernetes.io/instance` runs it on the app's node.

`EXTRA_FILES` on a job lists glob patterns, relative to the config volume, of files copied next to the dumps. A pattern that matches nothing fails the job.

| App | Files | Holds |
|-----|-------|-------|
| Jellyfin | `*.xml`, `*.json` | Server, network, encoding and database settings |
| Jellyfin | `data/root/default/*/*` | Library definitions and their paths |
| Jellyfin | `data/plugins/*/*` | Installed plugins and their configuration, including LDAP |
| Jellyfin | `data/data/device.txt`, `data/data/ScheduledTasks/*` | Server identity and task schedules |
| Seerr | `settings.json` | All settings, including its API key and the Jellyfin, Sonarr and Radarr connections |

Jellyfin's ASP.NET data-protection keys are readable only by its own user, so the job cannot copy them. Jellyfin creates new keys when none exist.

For Tdarr, the job copies the newest ZIP from Tdarr's backup folder. It checks the ZIP's integrity and rejects an archive older than 48 hours, so a stale source cannot pass as a fresh backup. Tdarr's own backup schedule must therefore write an archive at least daily. The nightly [restore test](../infrastructure/restore-test.md) unpacks the archive and starts Tdarr on it.

Uptime Kuma has its own job, `uptime-kuma-backup`, which does the same for `kuma.db` on Uptime Kuma's node.

## The Holder Deployment

`config-backup-holder` is a `pause` container that only keeps the `config-backups` PVC mounted.

!!! danger "Without the holder, this backs up nothing"
    Velero's file-system backup reads only volumes attached to a running pod. An unmounted PVC is captured with no data. Don't scale the holder to zero.

## Alerting

| Alert | Fires when |
|-------|-----------|
| `MediaConfigBackupStale` | A CronJob has no successful run in 36 hours, or has never reported one |
| `MediaConfigBackupFailed` | A backup Job failed |
| `MediaConfigBackupVolumeUnmounted` | The holder has no available replica, so Velero cannot see the volume |

## Restoring

The dumps are plain SQLite files on the `config-backups` volume. Follow [Backup & Restore](../runbooks/backup-and-restore.md#restoring-local-path-application-databases). Other apps' settings files, artwork and caches are not captured. qBittorrent's config is on NFS and follows the ordinary Velero path.
