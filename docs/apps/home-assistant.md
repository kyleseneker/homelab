# Home Assistant

Home Assistant is the home automation hub for device integrations, automations and dashboards. It runs as Home Assistant Container in the `home-automation` namespace ([ADR-029](../decisions/029-home-assistant.md)).

## Details

| Property | Value |
|----------|-------|
| Helm chart | `app-template` 5.4.0 ([bjw-s](https://bjw-s-labs.github.io/helm-charts)) |
| Image | `ghcr.io/home-operations/home-assistant`, pinned by version and digest |
| Port | 8123 |
| HTTPRoute | `ha.home.seneker.io` |
| Namespace | `home-automation`, Pod Security `restricted` |
| Argo CD app | `home-assistant` |

## Key Configuration

- Runs as UID 1000 with a read-only root filesystem, no capabilities, `RuntimeDefault` seccomp and no ServiceAccount token. The image runs without s6-overlay.
- Scheduled only on workers labelled `home.seneker.io/iot-vlan=true`, which can carry its IoT VLAN attachment ([ADR-028](../decisions/028-multus-iot-attachments.md)).
- The image rebuilds its Python virtualenv at `/config/.venv` whenever the image changes. It is an `emptyDir`, outside the config volume and its backups.
- `configuration.yaml` comes from the `home-assistant-configuration` ConfigMap, mounted read-only. Reloader restarts the pod when it changes. It sets the external and internal URL to `https://ha.home.seneker.io`. Automations, scripts and scenes made in the UI stay in their own files on the config volume.
- HTTP settings are UI state under **Settings** > **System** > **Network**, stored in `/config/.storage/http`. Home Assistant imports an `http:` YAML block only once and ignores it afterwards. Set **Use X-Forwarded-For** on, **Trusted proxies** to `10.0.0.0/8`, **IP ban** on, and **Login attempts threshold** to 5. The gateway connects from the pod CIDR, and only the gateway and Prometheus may reach port 8123, so no other pod can forge a client address. Until the trusted proxies are set, requests through the gateway get HTTP 400.
- The network adapter is UI state under **Settings** > **System** > **Network** > **Network adapter**, stored in `/config/.storage/core.network`. The `network` integration takes no YAML. **Autoconfigure** is off and only `net1` (192.168.20.10) is enabled. Auto-detection picks the interface that routes multicast, which is Cilium's `eth0`, so mDNS and SSDP discovery would never see VLAN 20. A change takes effect after a restart.

## Storage and Backups

| Volume | Storage | Purpose |
|--------|---------|---------|
| `home-assistant-config` | `proxmox-lvm`, 5Gi | `/config`, including the recorder's SQLite database, which must not live on NFS |
| `home-assistant-backups` | `nfs-client`, 10Gi | `/config/backups`, Home Assistant's native encrypted backups |

Velero's schedules include the namespace and copy only the backups volume. `home-assistant-backup-holder`, a `pause` pod on Home Assistant's node, mounts it read-only for Velero. The Home Assistant pod excludes every volume from Velero, so the plaintext `.storage` leaves the node only inside Home Assistant's encrypted backups. A restore of the backups volume never needs the pod with the IoT attachment.

Native backups are UI state under **Settings** > **System** > **Backups**:

- **Automatic backups**: daily at 8:00 PM, keeping 7, including history. That is before Velero's daily copies, so the copy Velero takes is about an hour old ([ADR-041](../decisions/041-recovery-objectives.md)).
- **Locations**: this system only, which writes to `/config/backups`. Encryption is set per location. Keep it on.
- **Encryption key**: store it in Vault before relying on a backup, since a restore needs it. With `VAULT_TOKEN` exported, the helper prompts for it:

```bash
make vault-put-secret SECRET_PATH=apps/home-assistant KEY=backup-encryption-key
```

The nightly [restore test](../infrastructure/restore-test.md) decrypts the newest backup with that key, so a missing or wrong key fails it.

`HomeAssistantBackupFailing` fires when the last automatic backup failed, the newest successful one is more than 36 hours old, a scheduled one is an hour overdue, or automatic backups are off. Until the first backup runs, only the schedule is checked. `HomeAssistantBackupVolumeUnmounted` fires when the holder is down.

## Network

- Ingress on 8123 comes only from the gateway and Prometheus. Egress is cluster DNS and public HTTPS. LAN or in-cluster integrations need an explicit rule.
- **IoT VLAN attachment**: `ha-iot` gives the pod `net1` at 192.168.20.10, MAC `02:00:00:14:00:0a`, IPv4 only, with only the connected route. It is recorded in `iot_nic.attachments` in `terraform/hosts/homelabk8s01/terraform.tfvars`, so the workers' Proxmox filter lets that address send. Changing the attachments recreates each worker's `ipfilter-net1` set, briefly dropping the attachment's IoT traffic.
- UniFi blocks household clients from 192.168.20.10. They use `ha.home.seneker.io`.

| Ports open from the IoT VLAN | Purpose |
|------------------------------|---------|
| UDP 5353 | mDNS |
| UDP 1900, and replies from UDP 1900 | SSDP |

## Monitoring

The `prometheus` integration exports every entity at `/api/prometheus`. Prometheus scrapes it each minute with the scrape user's long-lived token, from the `home-assistant-prometheus` Secret (Vault `homelab/apps/home-assistant`, `prometheus-token`). Blackbox probes `https://ha.home.seneker.io` through the gateway.

| Alert | Source | Severity | Condition |
|-------|--------|----------|-----------|
| `HomeAssistantMetricsUnavailable` | Prometheus | warning | No successful scrape for 15 minutes |
| `HomeAssistantBackupFailing` | Prometheus | warning | Last automatic backup failed, none succeeded in 36 hours, or none scheduled |
| `HomeAssistantBackupVolumeUnmounted` | Prometheus | warning | The backup holder has had no available replica for 30 minutes |
| `HomeAssistantLoginFailures` | Loki | warning | 3 or more failed logins or invalid tokens from one address in 15 minutes |
| `HomeAssistantIPBanned` | Loki | critical | Home Assistant banned an address |

The Loki rules are in `infrastructure/loki/home-assistant-rules.yml`, because the ruler loads rules only from the `monitoring` namespace.

### Scrape User

The token carries its user's rights, so it belongs to a dedicated non-admin user:

1. Under **Settings** > **People**, add a user named `prometheus` with **Can only log in from the local network** on and **Administrator** off. Give it a long random password and do not keep it. To rotate the token, the owner resets the password there. The local-only setting also applies to its token. Home Assistant refuses it from any address that is not private, loopback or link-local, and through Home Assistant Cloud. Prometheus scrapes from the pod network, which is private.
2. Sign in as `prometheus` in a private window, enable an authenticator app, and create a long-lived access token under the profile's **Security** tab.
3. Store it in Vault, then sign out:

    ```bash
    make vault-put-secret SECRET_PATH=apps/home-assistant KEY=prometheus-token
    ```

A rejected token counts as a failed login, so five failed scrapes ban the Prometheus pod's address. To rotate, create the new token, store it the same way, force an External Secrets refresh, wait for the scrape to succeed with it, and only then delete the old one ([secret rotation](../runbooks/secret-rotation.md)).

### Unbanning an Address

Bans persist in `/config/ip_bans.yaml`, and failed-login counts reset only on restart. Remove the address's entry, then restart:

```bash
kubectl -n home-automation exec -it deploy/home-assistant -- vi /config/ip_bans.yaml
kubectl -n home-automation rollout restart deploy/home-assistant
```

## Accounts

Every user has an authenticator app enabled. The owner creates non-admin accounts for household members under **Settings** > **People**. They sign in at `ha.home.seneker.io`.

## Onboarding

Deploy a new or recovered installation without the route and the attachment ([ADR-029](../decisions/029-home-assistant.md)). Onboard through a port-forward, so no one else can claim the owner account:

```bash
kubectl -n home-automation port-forward deploy/home-assistant 8123:8123
```

Then open `http://localhost:8123`, create the owner account, enable an authenticator app under the profile's Security settings, and set the HTTP settings above. The URLs come from `configuration.yaml`. Once the attachment is added, set the network adapter above and restart.

## Credentials Home Assistant Holds

None yet. Record each integration's credential here, so it can be revoked.
