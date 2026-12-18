proxmox_endpoint = "https://192.168.10.2:8006"
target_node      = "homelabpve01"

# Production's Packer template (ADR-037).
clone_template_id = 9000
ssh_public_key    = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOmaW09xCiEsBZzDCfoQMEDXOgDEle6VXfuVwmGkrcNR drill"

bridge     = "vmbr1"
gateway    = "172.26.0.1"
nameserver = "172.26.0.1"
username   = "drill"

agent_enabled = true
onboot        = false
tags          = ["drill", "k8s"]

# ADR-016 anti-spoofing: each NIC may send only from its drill address, the
# production addresses it carries and production's Gateway pool
# (192.168.10.200 -- .250), which the rebuild drill's Gateway takes.
l2_pool_cidrs = [
  "192.168.10.200/29",
  "192.168.10.208/28",
  "192.168.10.224/28",
  "192.168.10.240/29",
  "192.168.10.248/31",
  "192.168.10.250/32",
]

# Production's IoT NIC (ADR-028), untagged on the drill bridge.
iot_nic = {
  subnet = "192.168.20.0/24"
  attachments = [
    { name = "home-assistant", address = "192.168.20.10" },
  ]
}

# Machines carry production's hostnames and addresses, so restored
# certificates and manifests name them unchanged.
drills = {
  control-plane = {
    homelabk8s01-node-1 = {
      role         = "control-plane"
      ip           = "172.26.0.20/24"
      identity_ips = ["192.168.10.50"]
      vm_id        = 310
      cores        = 2
      memory       = 6144
      disk_size    = 32
    }
  }

  # Production's nodes built fresh, and a site machine standing in for the
  # NAS, the gateway's DNS and the offsite bucket.
  rebuild = {
    homelabk8s01-node-1 = {
      role         = "control-plane"
      ip           = "172.26.0.20/24"
      identity_ips = ["192.168.10.50"]
      nameserver   = "192.168.10.1"
      vm_id        = 310
      cores        = 2
      memory       = 6144
      disk_size    = 32
    }
    homelabk8s01-node-2 = {
      role         = "worker"
      ip           = "172.26.0.21/24"
      identity_ips = ["192.168.10.51"]
      nameserver   = "192.168.10.1"
      iot_nic      = true
      vm_id        = 311
      cores        = 4
      memory       = 8192
      disk_size    = 64
    }
    homelabk8s01-node-3 = {
      role         = "worker"
      ip           = "172.26.0.22/24"
      identity_ips = ["192.168.10.52"]
      nameserver   = "192.168.10.1"
      iot_nic      = true
      vm_id        = 312
      cores        = 4
      memory       = 8192
      disk_size    = 64
    }
    drill-site = {
      role         = "site"
      ip           = "172.26.0.30/24"
      identity_ips = ["192.168.10.10", "192.168.10.1"]
      vm_id        = 313
      cores        = 2
      memory       = 1024
      disk_size    = 64
    }
  }
}
