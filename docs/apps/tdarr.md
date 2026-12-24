# Tdarr

Tdarr scans the media libraries, checks that files are playable and normalises their audio and
containers. It does not re-encode video ([ADR-019](../decisions/019-transcode-policy.md)).

## Details

| Property | Value |
|----------|-------|
| Helm chart | `app-template` 5.4.0 ([bjw-s](https://bjw-s-labs.github.io/helm-charts)) |
| Image | `ghcr.io/haveagitgat/tdarr` |
| Ports | 8265 (web UI), 8266 (server) |
| HTTPRoute | `tdarr.home.seneker.io`, through the Authentik outpost |
| Namespace | `media` |
| Argo CD app | `tdarr` |
| Internal URL | `http://tdarr.media.svc.cluster.local:8265` |
| Configuration | `Tdarr` resource, reconciled by Arrchitect |

### Storage

| Volume | Type | Size | Mount Path | Notes |
|--------|------|------|------------|-------|
| `config` | PVC `tdarr-config` (`proxmox-lvm`) | 5Gi | `/app/server` | Server database and configuration |
| `data` | PVC (existing `media-data`) | -- | `/data` | Shared media library and transcode cache, mounted whole so the two share a filesystem |
| `dri` | hostPath | -- | `/dev/dri` | Intel GPU device |

Velero skips `data` and `dri`.

### Resources

| | CPU | Memory | Ephemeral storage |
|---|-----|--------|-------------------|
| Requests | 200m | 1Gi | 1Gi |
| Limits | 3000m | 4Gi | 4Gi |

The ephemeral-storage limit bounds what Tdarr can write to the node's root disk. Without it, an
oversized cache write can push the node into `DiskPressure`, which evicts every pod on it.

GPU limit: `gpu.intel.com/i915: 1`. `nodeSelector`: `gpu: intel`.

## Key Configuration

Environment from ConfigMap `media-env` (TZ, PUID, PGID) plus:

| Variable | Value | Notes |
|----------|-------|-------|
| `auth` | `false` | Tdarr turns on API authentication in a fresh config, and `/app/configs` is not persisted. The route is behind Authentik, and Arrchitect and Homepage call the API without a key |
| `serverIP` | `0.0.0.0` | |
| `serverPort` | `8266` | |
| `webUIPort` | `8265` | |
| `internalNode` | `true` | No separate node deployment is needed |
| `inContainer` | `true` | |
| `nodeName` | `InternalNode` | |
| `NODE_OPTIONS` | `--max-old-space-size=3072` | Node caps its own heap near 2 GB and exits below the container limit without this |

`ffmpegVersion` is left unset, so Tdarr runs the ffmpeg its image ships. Naming any other version makes the image's startup script remove the bundled ffmpeg and download that version from GitHub on every start, and the container cannot start without GitHub. The flows only copy streams and run decode health checks, which any recent ffmpeg handles.

## Configuration as Code

Libraries, flows and worker counts come from the `Tdarr` resource in
`apps/media/media-config/tdarr.yml`. Nothing here is set through the web UI.

The libraries run the community One Flow set with `disable_video: true`, so the flow performs
audio and container work and leaves the video stream untouched.

These settings matter and are easy to get wrong.

| Setting | Value | Why |
|---------|-------|-----|
| `folderWatching` | `false` | inotify does not work over NFS, and the watcher leaks memory (roughly 1.4 GiB/min) until the pod is OOM-killed |
| `scheduledScanFindNew` | `true` | Replaces folder watching. New files are found on an hourly scan |
| `containerFilter` | extension list | The scanner matches file extensions against this; an empty filter indexes nothing |
| `cache` | `/data/tdarr/cache` | The cache cleaner throws on every pass when this is unset. It must be on the NFS share, because the cache holds a full copy of the file being processed and a UHD remux is larger than a node's root disk |
| `decisionMode` | `flows` | Without it Tdarr builds classic plugin-stack jobs, which produce an empty ffmpeg command |
| `healthCheckMode` | `thorough` | Quick health checks call HandBrake, which this image does not ship |
| Save File stage | `replaceOriginalFile` | The stock flow moves output to a `done` folder and deletes the original, which removes the file from the library that Sonarr, Radarr and Jellyfin index |
| `variables` | per library | Flows read these as `args.userVariables.library.<key>`. Tdarr serves them from the `VariablesJSONDB` collection, one document per variable tagged `library:<id>`. A variable stored as a field on the library document arrives as `undefined` and fails the flow at the first plugin that parses it |

Health checks run on CPU workers (`healthcheckCpu: 1`, `healthcheckGpu: 0`). The GPU health-check
worker assumes NVIDIA decode and fails on this Intel GPU.

## Operating Notes

- The job queue is built at startup. A configuration change that affects queueing needs a pod
  restart before it takes effect.
- Job reports under `/app/server/Tdarr/DB2/JobReports/<footprintId>/` record the actual ffmpeg
  arguments and exit code, and are the fastest way to diagnose a failing job.
- `JobsJSONDB` records `workerGenus` per job, which distinguishes a flow job from a classic one.

## Dependencies

| Dependency | Purpose |
|------------|---------|
| Shared media (`media-data`) | Reads and writes the library |
| Intel GPU node | `/dev/dri` and `gpu.intel.com/i915` for the GPU transcode worker |
| [Arrchitect](arrchitect.md) | Reconciles libraries, flows and worker counts |

## Upstream

- [https://tdarr.io](https://tdarr.io)
