# Hardware Inventory

Physical hardware that makes up the homelab.

## Rack

### StarTech RK15WALLOA

Wall-mounted in a network closet. All equipment except the Dream Router 7 is installed here.

| Spec | Detail |
|------|--------|
| Model | RK15WALLOA |
| Type | 19" open-frame, 2-post wall-mount |
| Rack units | 15U |
| Depth | Adjustable 12-20" |
| Weight capacity | 198 lb (90 kg) |
| Mounting holes | Square, M6 cage nuts |
| Material | SPCC cold-rolled steel |

The frame is a top and a bottom bracket screwed to the wall, joined by two L-shaped front posts. Equipment hangs from the front posts only, and the frame has no cable management of its own. Each post's flange leaves a gap beside the equipment that a cable bundle fits in.

## Rack Layout

```mermaid
block-beta
  columns 1
  panel["U15: UniFi 24-port blank keystone patch panel"]
  sw["U14: USW-16-PoE"]
  free["U10-13: Free"]
  ms01["U8-9: Minisforum MS-01 on a 2U shelf"]
  nas["U6-7: UNAS Pro"]
  brush["U5: UniFi brush panel"]
  pdu["U3-4: USP PDU Pro"]
  ups["U1-2: CyberPower CP1500PFCRM2U"]
  style free stroke-dasharray: 5 5
```

The PDU's outlets face the front, so its short cords pass through the brush panel to the equipment behind.

The Dream Router 7 sits on the main floor and connects to the closet via a single Gigabit Ethernet uplink. [Network Infrastructure](../architecture/network-infrastructure.md#physical-topology) covers the network links.

## Compute

### Minisforum MS-01 (homelabpve01)

Proxmox VE hypervisor. Runs all Kubernetes VMs.

| Spec | Detail |
|------|--------|
| Model | MS-01-S1390 (barebones) |
| CPU | Intel Core i9-13900H (6P+8E / 20T, up to 5.4 GHz, vPro Enterprise); core 12 isolated, 18 threads scheduled, capped at 5.2 GHz |
| RAM | Crucial CT2K32G52S42U5 (2x32 GB DDR5-5200 SO-DIMM, dual-channel) |
| Storage | WD Black SN850X 2TB NVMe (PCIe 4.0 x4, M.2 2280 slot 1) |
| iGPU | Intel Iris Xe (i915, PCI 0000:00:02.0, passed through to K8s via VFIO) |
| NICs | 2x Intel X710 10G SFP+, 1x Intel I226-V 2.5G RJ45 (nic0), 1x Intel I226-LM 2.5G RJ45 (nic1, vPro/AMT) |
| Expansion | 1x PCIe 4.0 x16 (half-height single-slot), 2x M.2 NVMe (slot 2: PCIe 3.0 x4, slot 3: PCIe 3.0 x2) |
| Other I/O | 2x USB4 (40 Gbps), 3x USB 3.2, 2x USB 2.0, HDMI 2.0 |
| Wireless | Intel AX211 (Wi-Fi 6E + Bluetooth 5.2), unused |
| Management | Intel AMT (vPro Enterprise); static 192.168.99.5 on Management VLAN 99, TLS only; host console on Serial-over-LAN `ttyS4` (ADR-017) |

**In use:** nic0 (2.5G RJ45) to USW-16-PoE port 2 for the Proxmox host bridge. nic1 (2.5G RJ45) to port 4 for Intel AMT; the host keeps it up with no address. NVMe slot 1. iGPU via VFIO passthrough.

**Available:** 2x 10G SFP+, PCIe x16 slot, 2x M.2 NVMe slots.

**Kernel:** pinned to the 7.0 series by `pve_patch_window_kernel_series: "7.0"`, which makes each patch window pin the newest installed 7.0 kernel with `proxmox-boot-tool kernel pin`. A newer series that Proxmox makes the default is installed but not booted until it is tested here, including the PCI serial port the AMT console uses. To move to it, change the variable, apply the `pve_patch_window` role and pin the new kernel. If a 7.0 kernel fails to boot, choose the installed 6.17 kernel in GRUB through the [AMT console](../runbooks/intel-amt-console.md#recover-a-host-that-will-not-boot).

**CPU power:** the `pve_cpufreq` role replaces the Proxmox default `performance` governor, which holds every busy core at its top turbo frequency and voltage, with `powersave` and the `balance_performance` energy preference, so the processor picks its own frequency. `pve_cpufreq_max_khz: 5200000` removes the favored cores' 5.4 GHz bin; the other cores already top out at or below 5.2 GHz. Both keep the cores off the 100°C throttle limit the built-in cooler otherwise lets them reach at light load.

#### Known Issues

**CPU core 12 corrupts memory under load (mitigated: core isolated).** Physical core 12, logical CPUs 6 and 7, is one of the two favored cores that boost to 5.4 GHz. Processes on it crash or read corrupted data, mostly around boot and shutdown, and load on that core can oops the kernel. In-Band ECC is on and logs no memory errors, so the fault is in the core. It reproduces at the stock 5.4 GHz maximum, not in steady state or under full-chip load, where the core runs at 4.9 GHz or below.

- **Mitigation:** `pve_isolate_cpus_list: "6,7"` sets `isolcpus=6,7` through the `pve_isolate_cpus` role, leaving 18 threads for the host and VMs. Keep it even with the 5.2 GHz cap, since a guest scheduled on the core would get corrupted memory.
- **Defenses:** `pve_guests_retry` retries guest autostart when it fails, and `pve_coredump` keeps crash dumps (`coredumpctl list`, `coredumpctl info <pid>`). `pve_disable_ksm` stays because a `ksmd` oops on this core wedged guests.
- **Fix:** the CPU is soldered, so replacement means a warranty claim on the unit. Minisforum's US policy covers units bought from its US store and excludes unauthorized disassembly, so do not open the unit (for example, to repaste it) before deciding on a claim. After a replacement, remove `pve_isolate_cpus_list` from the host inventory and revisit `pve_cpufreq_max_khz`.
- **Reproducer:** a loop pinned to CPU 6 (`taskset -c 6`) that loads Proxmox's Perl API modules fails within a minute at 5.4 GHz. Run it only in a maintenance window with a hang watchdog, because a dead task blocks a plain loop and delays shutdown by several minutes.

#### VM Allocation

| Node | Role | vCPU | RAM | PCI Passthrough |
|------|------|------|-----|-----------------|
| homelabk8s01-node-1 | Control plane | 2 | 8 GB | -- |
| homelabk8s01-node-2 | Worker | 4 | 12 GB | -- |
| homelabk8s01-node-3 | Worker | 4 | 12 GB | Intel Iris Xe (i915) |

Production allocation: 10 vCPU / 32 GB of 14C / 64 GB physical. Each worker can hold the other's movable workloads during a drain.

#### Recovery Drill Machines

| Drill | Node | vCPU | RAM | Network |
|-------|------|------|-----|---------|
| Control plane | homelabk8s01-node-1 (VM 310) | 2 | 6 GB | Internal `vmbr1` |

Drill machines exist only during a drill and do not start with the host. They clone production's Packer template onto independent disks from a separate Terraform workspace. During a control-plane drill, total VM allocation is 12 vCPU / 54 GB. See [Recovery Drills](../runbooks/recovery-drills.md).

## Networking

### UniFi Dream Router 7

Router, firewall, and UniFi Network controller. Located on the main floor with a Gigabit Ethernet uplink to the USW-16-PoE in the network closet.

| Spec | Detail |
|------|--------|
| Model | UDR7 |
| WAN | 1x 10G SFP+ (WAN2, Google Fiber), 1x 2.5G RJ45 (Port 4, WAN1, unused); both default to WAN and either can be reassigned to LAN |
| LAN | 3x 2.5G RJ45 (1x PoE) |
| Wi-Fi | Tri-band Wi-Fi 7 (2.4 / 5 / 6 GHz, up to 10.6 Gbps aggregate) |
| IDS/IPS | 2.3 Gbps throughput |
| Storage | 64 GB microSD (pre-installed, UniFi Protect NVR) |
| Power | Internal 50W AC/DC, 26W max draw (excluding PoE) |

WireGuard VPN server and UniFi Teleport are enabled.

### USW-16-PoE

| Spec | Detail |
|------|--------|
| Model | USW-16-PoE |
| Ports | 16x GbE RJ45 (8x PoE+), 2x 1G SFP |
| PoE budget | 42W (802.3af/at, 32W max per port) |
| Switching capacity | 36 Gbps |

### U6 Extenders

Wi-Fi 6 access points deployed throughout the house. Plug into a standard wall outlet.

| Spec | Detail |
|------|--------|
| Model | U6-Extender |
| Wi-Fi | Dual-band Wi-Fi 6 (2.4 GHz 2x2 / 5 GHz 4x4, up to 5.3 Gbps aggregate) |
| Coverage | ~1,250 ft² per unit |
| Power | Wall outlet (100-240V AC) |

## Storage

### UNAS Pro

| Spec | Detail |
|------|--------|
| Model | UNAS-Pro |
| Drive bays | 7 (2.5"/3.5" SATA) |
| Installed | 1x WD80EFPX (WD Red Plus 8 TB, 5640 RPM, 256 MB cache, CMR) |
| Pool | Single drive |
| Export | NFS at `192.168.10.10` on the Homelab VLAN using the UniFi volume UUID path recorded in `ansible/inventory/homelabk8s01/group_vars/all.yml` |
| Network | GbE RJ45 to USW-16-PoE; 10G SFP+ unused |
| Rack size | 2U |

Serves all NFS-backed PersistentVolumes for the Kubernetes cluster via the `nfs-client` StorageClass.

## Power

The APC UPS on the main floor carries the internet connection. The CyberPower UPS in the rack carries everything in the closet through the PDU, and reports its status to the Proxmox host over USB.

```mermaid
graph LR
    subgraph main_floor ["Main Floor"]
        APC["APC Back-UPS Pro 1500"]
        FIBER["Google Fiber ONT"]
        DR7["UniFi Dream Router 7"]
        APC --> FIBER
        APC --> DR7
    end

    subgraph rack ["Network Closet"]
        UPS["CyberPower CP1500PFCRM2U"]
        PDU["USP PDU Pro"]
        SW["USW-16-PoE"]
        NAS["UNAS Pro"]
        MS01["Minisforum MS-01"]
        UPS -->|"battery outlet"| PDU
        PDU --> SW
        PDU --> NAS
        PDU --> MS01
        UPS -.->|"USB status"| MS01
    end
```

### CyberPower CP1500PFCRM2U

Pure sine wave rackmount UPS protecting all rack equipment via the PDU.

| Spec | Detail |
|------|--------|
| Model | CP1500PFCRM2U |
| Capacity | 1500VA / 1000W |
| Output | Pure sine wave |
| Outlets | 8x NEMA 5-15R (all battery + surge protected) |
| Interface | USB-B (HID), serial DB9 |
| Display | Color LCD |
| Rack size | 2U |

### APC Back-UPS Pro BN1500M2

Battery backup for the internet uplink and router. Located on the main floor.

| Spec | Detail |
|------|--------|
| Model | BN1500M2 |
| Capacity | 1500VA / 900W |
| Output | Stepped approximation to sine wave |
| Outlets | 6x battery + surge, 4x surge only |
| Protected devices | Google Fiber ONT, UniFi Dream Router 7 |

### USP PDU Pro

Per-outlet power monitoring and remote switching for all rack equipment. Powered by the CyberPower UPS.

| Spec | Detail |
|------|--------|
| Model | USP-PDU-Pro |
| Outlets | 16x NEMA 5-15R (individually switchable, 125V/15A, 1875W max total) |
| USB | 4x USB-C (20W max total) |
| Network | 1x 100M RJ45, 3x GbE RJ45 |
| Rack size | 2U |
