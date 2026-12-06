proxmox_endpoint = "https://192.168.10.2:8006"
target_node      = "homelabpve01"

# Production's Packer template (ADR-037).
clone_template_id = 9000
ssh_public_key    = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOmaW09xCiEsBZzDCfoQMEDXOgDEle6VXfuVwmGkrcNR homelabrestore01"

bridge     = "vmbr1"
gateway    = "172.26.0.1"
nameserver = "172.26.0.1"
username   = "drill"

agent_enabled = true
onboot        = false
tags          = ["drill", "k8s"]

# ADR-016 anti-spoofing: each NIC may send only from its node address, its
# production address and the drill Gateway pool.
l2_pool_cidrs = ["172.26.0.240/28"]

drills = {
  control-plane = {
    # Production's hostname: the restored kubelet credentials name this node.
    homelabk8s01-node-1 = {
      role = "control-plane"
      ip   = "172.26.0.20/24"
      # Production's address: the restored certificates and manifests name it.
      identity_ip = "192.168.10.50"
      vm_id       = 310
      cores       = 2
      memory      = 6144
      disk_size   = 32
    }
  }
}
