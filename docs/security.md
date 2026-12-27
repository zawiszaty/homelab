# Host security

Use an SSH key enrolled on both hosts. Keep the controller's .env private (0600).
ANSIBLE_SSH_PASSWORD is used for sudo only. ANSIBLE_VAULT_PASSWORD unlocks
ansible/group_vars/all.yml. Back up the encrypted inventory and the Vault password
separately. Neither is tracked in Git.

Run the standalone host policy from the repository root after verifying key access.
This disables SSH passwords and root SSH. It also installs an independent nftables
table for selected published container ports. Review the trusted NAS subnet first.

```bash
. .env
export ANSIBLE_SSH_PASSWORD ANSIBLE_VAULT_PASSWORD
ansible-playbook -i ansible/inventory.ini ansible/harden.yml \
  --vault-password-file ansible/vault-password \
  -e "ansible_become_password={{ lookup('env', 'ANSIBLE_SSH_PASSWORD') }}"
```

The worker allows forwarded port 9100 from the NAS. NAS restrictions cover selected
Docker DNAT traffic on the default interface. They supplement router policy and
filter selected host services. To undo these rules, disable homelab-firewall.service and
delete only the inet homelab table. Keep an existing SSH session open while testing.

For a new Immich installation generate a random alphanumeric database password
of at least 32 characters. On an existing database change the PostgreSQL role
password together with the Vault value before recreating the services.

The scheduled Restic job covers PostgreSQL and Nextcloud MariaDB dumps. It excludes user files and photos. The NAS must have a running nextcloud-db container.

Promtail reads logs via an internal API proxy. It assumes non-TTY containers and receives only the framing flag and ID for inspection. Recreate log-api when its nginx configuration changes. Authentik uses the embedded outpost. Docker-managed outposts require separate configuration.

## LAN and VPN access

The host policy uses the default interface subnet and the existing OpenVPN pool
configured in `homelab_vpn_network`. It filters selected input and Docker forwarding ports, including
the NAS app backends. HTTPS, HTTP, torrent peer traffic and OpenVPN remain
available under the existing router rules. The policy does not provide complete
network isolation for devices on the LAN.

## Samba

Home Assistant uses storage/ha_backup through a bind mount.
Reserve its address in DHCP. Only localhost and Home Assistant can use storage.
Mount movies, tv, music, downloads and XD separately for read access.
Samba manages the existing account password on the NAS. Ansible only uses
`samba_password` to create a new account. Remove it from Vault after setup.
Coordinate future password changes with the Home Assistant mount.

## Reverse proxy

Run ansible/proxy-https.yml to maintain the Nginx Proxy Manager custom include.
All proxy hosts must have valid TLS certificates. The include redirects HTTP to
HTTPS except for ACME challenges. Force SSL switches in the UI only reflect
per-host settings. Check the custom include before adding any HTTP-only host.

Traefik on serwer1 was stopped on 2026-12-26. No configuration files were
present in its mounts. The stopped container retains its previous settings.
Starting it again would publish ports 80 and 443 and restore Docker socket access.

## Scheduled maintenance

The regular deployment includes ansible/maintenance.yml. To update monitoring
alone, run that playbook with the inventory and Vault arguments shown above.
Both machines refresh Ubuntu package lists and install eligible security updates
daily. Only apt-daily.service has a 45 minute timeout. Package installation
keeps its normal timeout. The guarded reboot timer handles required reboots.

The following systemd timers use Warsaw time for calendar dates.

| Timer | Schedule | Scope |
|---|---|---|
| homelab-containers | Every minute | Both hosts, container states and expected names |
| homelab-health | Hourly | APT, reboot flag, SMART, NAS RAID and proxy certificates |
| homelab-diun | Daily 08:15 | Public registry tags of running NAS images |
| homelab-weekly | Monday 09:00 | Slack summary from Prometheus |
| homelab-restore | First day of the month 06:00 | Local database restore test |

Each machine records running container names on first deployment in
/var/lib/homelab/expected-containers. Update this list when retiring or adding
services. Keep temporary containers out of the list. A SMART value of -1 means
the collector could not read disk health. The NAS expects md0.

Diun runs once per day without a Docker socket. It compares current tags and
sends change notifications using the existing Slack webhook. For n8n it uses
the equivalent docker.io/n8nio repository. Local builds and new version tags
are outside this check. Dependabot checks tracked Compose files weekly.
Neither service installs new containers. The worker currently uses the same
node-exporter image as the NAS.

Use `sudo /usr/local/bin/homelab-weekly --preview` on NAS to inspect the report
without sending it. Inspect service results with `journalctl -u homelab-health`
and `systemctl list-timers 'homelab-*'`. The monthly restore uses recent local
PostgreSQL and MariaDB dumps in temporary network-isolated containers. It
checks that the databases contain tables. It does not test the offsite copy
or restore user media. Keep the existing Grafana Slack policy in place.

## Automatic reboots

The NAS checks at 04:45 and the worker at 05:30 Europe/Warsaw. Missed windows
do not run later. Both hosts require /run/reboot-required, healthy local
services, a successful Slack notification and a second check after 60 seconds.
Active package jobs, backups or failed checks defer the reboot until the next night.
The NAS also checks its RAID, mounts and last database backup. The worker checks
Jellyfin, Immich, Grafana, Authentik and Nextcloud on the NAS over the LAN.
It does not have SSH access to the NAS.

Run `sudo /usr/local/bin/homelab-reboot check` for a read-only readiness test.
The post-boot service waits up to 15 minutes for applications, then reports
the result on Slack. A host that cannot boot cannot send that report.
Use `systemctl disable --now homelab-reboot.timer` to suspend future windows
and update the playbook before the next deployment.
