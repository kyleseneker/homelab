# Drill Fence

The drill fence is the network boundary around recovery drill clusters on the Proxmox host ([ADR-037](../decisions/037-disposable-recovery-drills.md)). Drill machines on `vmbr1` have no route off the bridge. Three services on the host are their only way out: a pull-through cache for container images, a forward proxy that allows only listed hosts, and time.

## Details

| Field | Value |
|-------|-------|
| Packages | Debian `squid`, `docker-registry` (CNCF Distribution) and `chrony` |
| Installed by | `pve_drill_fence` Ansible role (`make drill-fence`, after `make pve-firewall`) |
| Bridge | `vmbr1`, no physical ports, `172.26.0.0/24`; the host is `172.26.0.1` |
| Forward proxy | `172.26.0.1:3129`; Proxmox's SPICE proxy holds 3128 |
| Registry caches | `172.26.0.1:5001` to `5007`, one per upstream registry |
| Time | NTP on `172.26.0.1` |
| Check | `make drill-fence-check` |

## How It Works

`drill-fence.service` loads the `inet drill_fence` nftables table, then brings up `vmbr1`. From the bridge, the host accepts only the proxy, cache and NTP ports on `172.26.0.1`. It rejects everything else addressed to the host, so those connections fail at once. Traffic for anywhere else is dropped, because the host does not route at all (`net.ipv4.ip_forward = 0`), and the table also rejects anything that would be forwarded off the bridge. The Proxmox host firewall admits the same ports from the bridge through `pve_firewall_host_rules`. The role replaces only its own table and never flushes the host ruleset.

### Forward Proxy

Squid accepts requests from the bridge only, allows HTTPS tunnels and plain HTTP to listed hosts, and caches nothing. The list is `pve_drill_fence_proxy_hosts`:

| Group | Hosts | Used by |
|-------|-------|---------|
| KMS | `kms.us-east-1.amazonaws.com` | Vault's seal and the KMS plugin |
| Images | `public.ecr.aws` and the CloudFront host it serves blobs from | containerd on drill nodes, for ECR Public |
| Git and releases | `github.com`, `raw.githubusercontent.com`, `release-assets.githubusercontent.com` | Argo CD, its install manifest and the Cilium CLI |
| Packages | The Ubuntu archive and security mirrors, and the Docker and Kubernetes package repositories | The node roles |
| Charts | Every chart repository in the cluster's `config.yml` files, Cilium's, and `ghcr.io` for OCI charts | Argo CD and the Cilium install |

Nothing that production's workloads write to is on the list. S3, Route 53, Let's Encrypt and Slack are all refused. Only clients that a drill points at the proxy use it, and recovered workloads are not among them.

`tests/test_drill_fence.py` fails CI when a chart repository, remote kustomize base or node download in production's definition is missing from the list. Squid's access log, `/var/log/squid/access.log`, records every request, including refused ones.

### Registry Caches

Each upstream registry gets its own Distribution instance in proxy mode, which serves pulls and refuses pushes. Drill nodes point containerd at these caches:

| Registry | Port |
|----------|------|
| `docker.io` | 5001 |
| `ghcr.io` | 5002 |
| `quay.io` | 5003 |
| `registry.k8s.io` | 5004 |
| `lscr.io` | 5005 |
| `reg.kyverno.io` | 5006 |
| `us-docker.pkg.dev` | 5007 |

The caches pull anonymously and store content under `/var/lib/drill-registry`. Docker Hub rate-limits anonymous pulls. A refused pull shows up as a 500 from the cache with `toomanyrequests` in its journal, and passes on retry. A registry that is not listed has no way in, so an image from one fails to pull in a drill and has to be added here.

ECR Public cannot be cached this way. Distribution checks each blob with a HEAD request before fetching it, and ECR Public answers that with 401 whatever token it gets. Drill nodes give containerd the proxy instead, and it pulls `public.ecr.aws` images straight from the source. Production takes only Argo CD's Redis from there.

### Time

chrony on the host serves the bridge. Drill machines cannot reach public time servers, and KMS rejects requests signed with a skewed clock.

## Fence Check

`drill-fence-check` proves the fence from a scratch address, `172.26.0.254`, in a network namespace attached to the bridge. The role runs it after every change. It checks that:

- the host does not route
- the internet, the router, the Proxmox API and the NAS cannot be reached directly
- the proxy allows KMS and ECR Public, and refuses S3, Route 53, Let's Encrypt and Slack
- each cache serves an image production runs, down to its config blob, and refuses a push
- the host answers NTP

It needs no drill machines. Run `make drill-fence-check` before each drill.

## Not Covered

- Any client on the bridge can use the proxy. The list holds only public read-only sources and KMS, and the drill's KMS credentials can only encrypt and decrypt with the Vault seal key and the etcd encryption key.
- The services run all the time but listen only on the bridge address.
- Drill machines can reach each other. The bridge is the drill's own network. The table's forward chain accepts traffic that enters and leaves `vmbr1`, because with the Proxmox firewall on, bridged frames also pass through the forward hook (`bridge-nf-call-iptables`).
