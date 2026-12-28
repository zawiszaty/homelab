#!/bin/bash
set -euo pipefail
# Compare actual PID namespaces, including after an in-place Docker restart.
cd "$(dirname "$0")/.."
exec 9>/run/homelab-tracing.lock
flock -n 9 || exit 0
targets=$(docker compose --profile tracing config --format json | python3 -c '
import json,sys
for name,svc in json.load(sys.stdin)["services"].items():
    if name.startswith("beyla-"):
        print(name,svc["pid"].split(":",1)[1])
')
namespace() {
    local pid
    pid=$(docker inspect -f '{{.State.Pid}}' "$1" 2>/dev/null) || return 1
    readlink "/proc/$pid/ns/pid"
}
while read -r sensor target; do
    [[ -n "$sensor" ]] || continue
    wanted=$(namespace "$target") || continue
    actual=$(namespace "observability-$sensor-1" || true)
    if [[ "$wanted" != "$actual" ]]; then
        docker compose --profile tracing up -d --no-deps --force-recreate "$sensor"
        sleep 3
    fi
done <<< "$targets"

volume=$(docker volume inspect observability_tempo_data -f '{{.Mountpoint}}')
bytes=$(du -sb "$volume" | cut -f1)
metrics=/var/lib/node_exporter/textfile_collector
if [[ -d "$metrics" ]]; then
    printf 'homelab_tempo_storage_bytes %s\n' "$bytes" > "$metrics/tempo.prom.tmp"
    mv "$metrics/tempo.prom.tmp" "$metrics/tempo.prom"
fi

# Nextcloud is deployed separately. Restore the Apache drop-in on replacement.
if namespace nextcloud-app >/dev/null; then
    docker exec -i nextcloud-app sh -ec '
        config=/etc/apache2/conf-enabled/homelab-trace.conf
        candidate=$(mktemp)
        trap "rm -f $candidate" EXIT
        cat > "$candidate"
        if cmp -s "$config" "$candidate"; then exit 0; fi
        apachectl -t -c "Include $candidate"
        install -m 0644 "$candidate" "$config"
        apachectl -k graceful
    ' < tracing/nextcloud.conf
fi
