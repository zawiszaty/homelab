# HTTP tracing

## Find a slow or failed request

Open **HTTP traces** in Grafana. Start with server latency, error rate and
the five highest P95 values. The dependency panel shows request rates by
caller and destination. In **Explore**, select **Tempo** and open the
service graph for the topology. Database nodes represent protocols detected
at clients. Multiple PostgreSQL or Redis instances share the same node.

Use TraceQL to find requests observed on both sides of the proxy.

```traceql
{resource.service.name = "reverse-proxy"} && {resource.service.name = "immich"}
```

Open a span's logs to find the corresponding sanitized span summaries in
Loki. The TraceID link returns to Tempo. These summaries have a `tid`
field. Existing application logs without trace IDs remain searchable by
container and time. Allow up to a minute for sampling and indexing.

## Data flow and limits

- OpenResty starts a fresh W3C trace on HTTPS requests to proxy hosts.
  This boundary replaces incoming trace context. The proxy emits its
  server span and, for single upstream timings, a client span through
  a private Unix socket. Export runs asynchronously and can drop spans
  when overloaded. Client durations use Nginx upstream timings.
- Beyla observes selected application PID namespaces. See the tracing
  profile in Compose for the target list. PostgreSQL and Redis spans
  come from client traffic. No database credentials are required.
  Background jobs, encrypted protocols and internal functions can have
  incomplete coverage. Minecraft game traffic and SMB are outside this scope.
- Worker Grafana uses its native OTLP exporter. A loopback socket passes
  gRPC through SSH to the NAS. The dedicated key is restricted to the
  worker address and a forced TCP client command. Host keys are pinned.
  The two local listeners use loopback only. No router changes are needed.
- Alloy restricts resource and span attributes, replaces operation names
  and clears status messages. The worker pipeline also drops span events.
  Review instrumentation scopes, links and events before adding producers.
  Keep OTLP private. The receivers trust their local senders.
- Prometheus receives span and service graph metrics before sampling.
  Alloy waits 20 seconds, keeps errors including HTTP 4xx and 5xx and
  traces lasting at least 500 ms, and samples 10% of the rest. The buffer
  holds 5,000 traces. Late spans and overload can cause incomplete results.
- Tempo retains blocks for seven days on the Docker volume. The dashboard
  shows volume size and root filesystem usage. Retention runs periodically
  and does not impose a hard quota. No notifications are configured here.

## Deploy and verify

Deploy the NAS observability stack through the infrastructure tasks first.
Run `ansible/proxy-https.yml` to validate and reload the OpenResty policy,
then `ansible/tracing.yml` with both inventory hosts available. Use the same
inventory, vault and privilege settings as the other playbooks. The latter
playbook requires OpenSSH and /usr/bin/nc on the NAS. It restarts worker
Grafana when its exporter configuration changes.

From the deployed observability directory on the NAS, run these checks.

```sh
docker compose --profile tracing config -q
docker compose run --rm alloy validate /etc/alloy/config.alloy
systemctl start homelab-tracing.service
systemctl status homelab-tracing.timer
docker compose ps
docker exec observability-grafana-1 wget -qO- http://tempo:3200/ready
```

Recreate Alloy after replacing its bind-mounted file. Atomic file
replacement can leave a running container reading an older version.
The systemd timer checks PID namespaces every two minutes and recreates
missing or stale sensors for running targets. It also updates the Tempo
volume metric. To apply changed sensor configuration, explicitly recreate
the affected sensor with the tracing profile enabled.

Beyla uses elevated eBPF and process capabilities within the selected
PID namespace. It has no Docker socket or host PID namespace. Network
namespace iterator errors at startup can limit discovery of existing
connections. Check fresh requests and span counts before diagnosing
a missing service. The sensors use private maps without profile correlation.
Do not enable privileged mode to silence these messages.

## Pause collection

Stop the reconciliation timer before stopping sensors. Existing traces
remain in Tempo.

```sh
systemctl disable --now homelab-tracing.timer
docker compose --profile tracing stop $(docker compose --profile tracing config --services | grep '^beyla-')
```

To stop proxy export, remove the tracing Lua blocks while retaining
the HTTPS redirect, validate Nginx and reload it. To stop worker export,
remove the Grafana tracing drop-in, reload systemd, restart worker Grafana
and disable the trace-forward socket. Revoke the dedicated authorized key
when retiring the worker permanently.
