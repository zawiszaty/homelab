# Homelab

This repository uses Ansible to configure hosts, install Docker, and deploy services with Docker Compose.

## Services

| Directory | Services |
| --- | --- |
| `media/` | Jellyfin, Seerr, Sonarr, Radarr, Lidarr, Prowlarr, qBittorrent, Bazarr, Autosubsync, Whisper, TVP Stream, and a separate flare-bypasser stack |
| `infrastructure/` | Nginx Proxy Manager, Authentik, n8n, Prometheus, Loki, Grafana, Promtail, and Node Exporter |
| `immich/` | Photo and video management |
| `our-new-home/` | A weekly real estate search agent deployed from a private repository |
| `workers/` | Node Exporter for worker hosts |

Ansible also manages Samba on the NAS and schedules maintenance on both hosts.
See [Security and maintenance](docs/security.md) for access controls, alerts, and automatic reboot windows.

## Deployment

Install Ansible on the control machine and verify SSH key access and sudo privileges on each host.

1. Copy the example configuration files.

   ```bash
   cp ansible/group_vars/all.example ansible/group_vars/all.yml
   cp ansible/inventory.example.ini ansible/inventory.ini
   ```

2. Set the host addresses and SSH users in the inventory. Keep the host names
   `nas` and `serwer1`, which the playbooks use to identify the servers.
3. Edit `ansible/group_vars/all.yml`. Set the storage paths, service domain,
   credentials, and Samba shares. Set `samba_password` only when creating the
   Samba account. Configure a dedicated deploy key for `our_new_home_repo`.
4. Protect the variables with Ansible Vault. Keep the local inventory, secrets,
   and Vault password out of Git.
5. Check the playbooks before deploying.

   ```bash
   ./run.sh --syntax-check
   ./run.sh
   ```

To deploy only the real estate agent, run `./deploy-our-new-home.sh`.
Ansible generates its remote `.env` file from the `our_new_home_*` variables.

## Media services

Seerr retains the `jellyseerr` service name and data directory so that existing
clients and configuration paths continue to work.

The Whisper worker runs alongside Autosubsync. It compares subtitle text with
speech in the same language and writes a separate file such as
`movie.en.whisper.srt`. It leaves the original subtitles intact and skips
language mismatches. If alignment fails, the worker can write a transcript
instead. Set `WHISPER_GENERATE_FALLBACK=false` to disable this behavior.

The default model is `small`. To change it, set `WHISPER_MODEL_SIZE` in the
media stack's remote `.env` file. The worker stores JSON reports in
`subtitle-sync-whisper/reports/` and processing state in `subtitle-sync-whisper/state/`.

## Backups and monitoring

The database backup job covers Authentik, Immich, and Nextcloud. It can copy
database dumps to Google Drive using Restic and rclone. Media and user files
are outside the scope of this job. See [Backup and restore](docs/backup-and-restore.md).

Grafana loads dashboards from `infrastructure/observability/grafana/dashboards/`
into the `Provisioned` folder. Use the `Homelab Healthcheck` dashboard to check
backup freshness and monitored hosts. Save custom dashboards in a separate
folder to keep them across deployments.
