# Proxmox Host Metrics

Prometheus scrapes node-exporter on the Proxmox host, `homelabpve01`, for the hardware the Kubernetes nodes cannot see from inside their VMs: the physical NVMe drive, the LVM thin pool that holds every VM disk, the CPU package temperature, and the host's own memory and root filesystem.

## Details

| Field | Value |
|-------|-------|
| Packages | Debian `prometheus-node-exporter`, `prometheus-node-exporter-collectors`, `nvme-cli` |
| Installed by | `pve_node_exporter` Ansible role (`make pve-node-exporter`) |
| Endpoint | `192.168.10.2:9100` (Homelab VLAN only) |
| Prometheus job | `proxmox-host`, instance `homelabpve01` |
| Scrape config | `kube-prometheus-stack/proxmox-host-scrape.yml` |
| Network policy | `prometheus` in `kube-prometheus-stack/networkpolicy.yml` |

## How It Works

The `pve_node_exporter` role installs node-exporter from the Debian repository and binds it to the host's Homelab VLAN address. The `prometheus-node-exporter-nvme` timer from the collectors package runs `nvme smart-log` every 15 minutes and writes `nvme.prom` into node-exporter's textfile directory, `/var/lib/prometheus/node-exporter`. The package's `apt` timer also publishes pending upgrades and `node_reboot_required`. The package ships `lvm-prom-collector` without a timer, so the role adds `prometheus-node-exporter-lvm.timer`, which runs it with `-t` every 5 minutes and writes the `local-lvm` thin pool's data and metadata use to `lvm.prom`. The `pve_acme` role's hourly `pve-certificate-metrics` timer writes `pve_certificate.prom` with the API certificate's expiry ([Proxmox CSI](proxmox-csi.md#certificate)).

The `ScrapeConfig` carries the `release: kube-prometheus-stack` label, which the chart's default `scrapeConfigSelector` matches, as the Blackbox `Probe` resources do. The nodes and the host share `192.168.10.0/24`, so scrapes do not cross the UniFi zone firewall. The gates are the Cilium egress policy and the host firewall, which accepts 9100 only from the node addresses.

The job is not named `node-exporter`. The chart's node rules, recording rules and dashboards select `job="node-exporter"` and aggregate it into cluster capacity, which would count the hypervisor's CPU and memory on top of the VMs that consume them. The homelab node-health rules (`HighNodeCPU`, `HighNodeMemory`, `NodeRootDiskFillingUp`, `NodeDiskPressure`) select no job, so they cover the host as well. Host-specific alerts are listed in [Alerting](alerting.md#proxmox-host-health).

!!! note "Memory alerts during a recovery drill"
    A drill machine takes memory that production's VMs already hold, so the host runs above 90% and `HighNodeMemory` fires for `homelabpve01` while a [recovery drill](../runbooks/recovery-drills.md) runs. If the host runs out of memory, its OOM killer stops a VM.

!!! note "The host is the cluster's failure domain"
    Prometheus runs in a VM on this host. These alerts cover the host degrading while it runs. A host outage takes Prometheus down with it, and the external Watchdog heartbeat detects that instead.

## Not Covered

- **SATA SMART**: the collectors package's `smartmon` timer runs only when `/dev/sd*` or `/dev/hd*` exists. The host has only the NVMe drive, which the `nvme` timer covers.
- **UNAS Pro**: the NAS is scraped over SNMP by the [SNMP Exporter](snmp-exporter.md), which does not cover its drives.

## Upstream Documentation

- <https://github.com/prometheus/node_exporter>
- <https://github.com/prometheus-community/node-exporter-textfile-collector-scripts>
