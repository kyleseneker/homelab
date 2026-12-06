# Hypervisor Network Isolation

The Proxmox host enforces [ADR-016](../decisions/016-vlan-segmentation.md#hypervisor-enforcement) below the firewall. `vmbr0` filters VLANs, each node NIC is an access port on one VLAN, and per-NIC filters limit the addresses a node may send from. This runbook covers changing those controls safely, testing them, and recovering when a change cuts off the host or a node.

| Control | Where | Setting |
|---|---|---|
| Datacenter firewall switch | `pve_firewall` role | `pve_firewall_enabled` |
| Host firewall allow-list ([ADR-016](../decisions/016-vlan-segmentation.md#proxmox-host-firewall)) | `pve_firewall` role | `pve_firewall_host_enabled`, `pve_firewall_host_rules` |
| VLAN-aware `vmbr0` trunking VLANs 99 and 20 | `pve_network` role | `pve_network_vlan_aware`, `pve_network_trunk_vlans` |
| Anti-spoofing IP filters on node NICs | `proxmox-vm` module | `l2_pool_cidrs` in each workspace's `terraform.tfvars` |
| Access-port NICs on the native VLAN | `proxmox-vm` module | `nic_vlan_id = 1` |
| Cilium VXLAN accepted only from node addresses | `proxmox-vm` module | `firewall_vxlan_peers`, set from the cluster's node addresses; needs the VM firewall |

The Ansible settings live in `ansible/inventory/homelabpve01/group_vars/all/vars.yml`. Drill machines get the same anti-spoofing filters from `terraform/hosts/homelabrestore01`, and the [drill fence](../infrastructure/drill-fence.md) isolates their bridge, `vmbr1`.

## Before you start

- **A way back if the host loses its network.** A bridge change touches the host's only data path. Open the Intel AMT Serial-over-LAN console before you start ([console runbook](intel-amt-console.md)), since it does not depend on the host network. Arm the revert timer as well.
- The cluster is healthy. Every node is Ready, Argo applications are Synced and Healthy, and no alerts are firing other than Watchdog.
- Record the baseline:

    ```bash
    ssh root@192.168.10.2 'bridge vlan show; cat /sys/class/net/vmbr0/bridge/vlan_filtering'
    # On a worker: expect no VLAN 99 frames
    ssh media@192.168.10.52 'sudo timeout 30 tcpdump -i eth0 -nn -e -c 5 vlan 99'
    ```

- For spoofing tests, pick an unused Homelab address and confirm nothing answers for it, for example `192.168.10.199`. It is outside the DHCP block, the node addresses and the L2 pool.

## Emergency rollback

These work from the Proxmox console when the network is unreachable.

| Symptom | Command on the host |
|---|---|
| A node lost its network after a firewall change | `pvesh set /cluster/firewall/options --enable 0` turns off every VM firewall at once |
| One VM NIC is misconfigured | `qm set <vmid> --net0 virtio=<mac>,bridge=vmbr0,firewall=0` |
| The host lost its network after a bridge change | `cp /etc/network/interfaces.<timestamp>~ /etc/network/interfaces && ifreload -a`, using Ansible's backup next to the file |

Afterwards, reset the matching setting in Git so the next run does not reapply the change.

## Turn the controls on

On a new host, or after a control was turned off, turn them on in this order and check the cluster between steps:

1. `pve_firewall_enabled`, with `make pve-firewall`. No VM is affected until its NIC has the firewall flag.
2. `pve_firewall_host_enabled`, with the management sources, local network and host rules set, then `make pve-firewall`.
3. `l2_pool_cidrs` in each workspace, applied [one node at a time](#change-node-nics). This sets each NIC's firewall flag and adds the anti-spoofing and VXLAN filters.
4. `pve_network_vlan_aware`, applied as in [Change the host bridge](#change-the-host-bridge), before any NIC is tagged. A tagged NIC on a bridge that is not VLAN-aware makes Proxmox create a separate per-VLAN bridge.
5. `nic_vlan_id = 1`, one node at a time.

## Change the firewall

Apply `pve_firewall_*` changes, including the host allow-list, with:

```bash
make pve-firewall
```

The role writes the host firewall before the datacenter switch. It writes the host firewall disabled unless `pve_firewall_host_enabled` is set, because once the switch is on, a host firewall with no setting defaults to enabled with a DROP input policy.

With the switch on, Proxmox sets `bridge-nf-call-iptables`, so bridged VM-to-VM traffic also passes the host's own nftables rules. A host rule that rejects forwarded traffic from a bridge also cuts the VMs on that bridge off from each other. That is why the drill fence's forward chain accepts traffic that stays on `vmbr1` before it rejects everything else from the bridge.

Verify:

- `pve-firewall status` reports `enabled/running`.
- The Proxmox UI and SSH answer on both `192.168.10.2` and `192.168.99.2`.
- All nodes are Ready, and NUT and host node-exporter metrics are still current.

## Change the host bridge

Use this for any `pve_network` change, such as adding a trunk VLAN.

1. Without someone at the console, arm a revert timer on the host first. It runs on the host itself, so it fires even if the network and your SSH session are gone:

    ```bash
    cp /etc/network/interfaces /root/interfaces.pre-vlan
    systemd-run --unit=pve-net-revert --on-active=300 --timer-property=AccuracySec=1s /bin/sh -c \
      "cp /root/interfaces.pre-vlan /etc/network/interfaces; ip link set vmbr0 type bridge vlan_filtering 0; ifreload -a"
    ```

2. Run:

    ```bash
    make pve-network
    ```

    The handler reloads networking. Taps that are already plugged keep their VLANs.

3. Verify on the host:
    - `cat /sys/class/net/vmbr0/bridge/vlan_filtering` is `1`.
    - In `bridge vlan show`, `nic0` lists VLAN 1 (PVID, untagged) and each trunk VLAN, and `vmbr0` lists VLANs 1 and 99. Each node's `net0` tap lists only VLAN 1, and each worker's `net1` tap only VLAN 20.
    - `ping 192.168.99.1` works from the host, and the workstation still reaches the switch, PDU and Proxmox on `192.168.99.2`.
    - All nodes are Ready and services respond.

    If any check fails, let the timer revert the host instead of repairing it in place. Once all pass, disarm it with `systemctl stop pve-net-revert.timer` and delete `/root/interfaces.pre-vlan`.

## Change node NICs

Changes to `l2_pool_cidrs`, `nic_vlan_id`, `iot_nic` or the node list change the NIC filters or tags. Proxmox re-plugs each affected tap, which briefly interrupts its traffic. Keep `nic_vlan_id = 1`, because a NIC without a tag on the VLAN-aware bridge receives VLANs 2 -- 4094.

1. Apply one node at a time, workers first:

    ```bash
    terraform -chdir=terraform/hosts/homelabk8s01 apply \
      -target='module.vm["homelabk8s01-node-2"]'
    ```

    After each node, check:
    - the node is Ready
    - `https://home.seneker.io` and `https://jellyfin.home.seneker.io` load, which exercises the L2 VIPs the node may answer for
    - NFS mounts respond
    - no Blackbox probe fails
    - NUT metrics are still current, since the exporter reaches `upsd` on the host itself

2. Run the [tests](#test-the-controls) that cover the change.
3. Run a full `terraform plan` and confirm it shows no changes.

## Test the controls

### Anti-spoofing

On a worker, with the address chosen earlier:

```bash
sudo ip addr add 192.168.10.199/32 dev eth0
ping -c2 -W2 -I 192.168.10.199 192.168.10.1    # expect: 100% packet loss
sudo ip addr del 192.168.10.199/32 dev eth0
```

### VXLAN filter

Each node's `vxlan-peers` set and its two rules accept UDP 8472 from the node addresses and drop it from anywhere else. Send a junk packet to a node's VXLAN port from the workstation while capturing on the node:

```bash
ssh media@192.168.10.52 'sudo timeout 10 tcpdump -i eth0 -nn -q "udp port 8472"' &
echo vxlan-filter-test | nc -u -w1 192.168.10.52 8472
```

The packet must not arrive, while VXLAN from the other nodes still does. `cilium-health status --probe` on every agent must report all nodes and endpoints reachable.

### Access ports

A passive capture for VLAN 99 on a node's `eth0` shows nothing:

```bash
ssh media@192.168.10.52 'sudo timeout 60 tcpdump -i eth0 -nn -e -c 5 vlan 99'   # expect: 0 packets
```

#### Tagged-frame test

Cilium's eBPF program on a node's `eth0` drops tagged frames from an ordinary VLAN interface before they leave the guest, so an `ip link add ... type vlan` test proves nothing. Send raw frames that bypass the qdisc layer, as root on a compromised node could, and capture along the path on the host. The interface names carry the node's VM ID (`202` here):

```bash
# On the host: the node's tap must show the frames; the bridge uplink must not
for i in tap202i0 fwpr202p0 nic0; do (timeout 10 tcpdump -i $i -nn -e "vlan 99" > /tmp/v99-$i.txt) & done

# On the node: three VLAN 99 ARP requests for 192.168.99.1
sudo python3 - <<'EOF'
import socket, struct, time
mac = bytes.fromhex(open("/sys/class/net/eth0/address").read().strip().replace(":", ""))
arp = struct.pack("!HHBBH6s4s6s4s", 1, 0x0800, 6, 4, 1, mac, socket.inet_aton("192.168.99.249"),
                  b"\x00" * 6, socket.inet_aton("192.168.99.1"))
frame = b"\xff" * 6 + mac + struct.pack("!HHH", 0x8100, 99, 0x0806) + arp
s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW)
s.setsockopt(263, 20, 1)  # SOL_PACKET, PACKET_QDISC_BYPASS
s.bind(("eth0", 0))
for _ in range(3):
    s.send(frame); time.sleep(0.5)
EOF
```

The tap and its `fwpr` peer each show three frames, and `nic0` shows none from the node's MAC. The bridge drops them at the port's VLAN filter.

## Add a VLAN

1. Tag the VLAN on switch port 2.
2. Append it to `pve_network_trunk_vlans` and apply it as in [Change the host bridge](#change-the-host-bridge), with the revert timer armed.
3. Give only the VMs that need it an access-port NIC, as `iot_nic` does for VLAN 20 on the workers ([ADR-028](../decisions/028-multus-iot-attachments.md)).
