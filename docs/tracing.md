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

Open a span's logs to find the matching Nginx access record, application
entries containing the trace ID and sanitized span summaries in Loki.
The TraceID link returns to Tempo for retained traces. Allow up to a
minute for sampling and indexing. Requests sampled out of Tempo still
have access logs.

- OpenResty emits a separate JSON access log to stdout, without paths,
  query strings, cookies, client IPs or upstream addresses.
- For Authentik, follow **Authentik request** from the proxy record to
  the application's own request ID. Only a 32-character hexadecimal
  response ID is recorded.
- The reconciliation service installs an Apache GlobalLog drop-in in
  the Nextcloud container and gracefully reloads Apache after validation.
  It records the incoming trace ID, method, status and elapsed time.
- Other applications may omit trace IDs. Their untagged messages remain
  searchable by container and time. Keep Beyla log injection disabled.
  Testing showed that rewriting stdout can produce NUL-filled records.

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

Beyla uses CAP_SYS_ADMIN to inspect connections that predate sensor
startup. This is a powerful capability even with syscall filtering.
Each sensor has a read-only root filesystem and shares only the target
PID namespace. It has no Docker socket or host PID namespace. The
seccomp allowlist limits setns to CLONE_NEWNET, blocks namespace
creation and excludes mount, unshare and ptrace. Validate the profile
on one sensor before upgrading Beyla. Check for iterator errors and
test a keep-alive connection across a sensor restart. Private BPF maps
do not support profile correlation.

## Pause collection

Stop the reconciliation timer before stopping sensors. Existing traces
remain in Tempo.

```sh
systemctl disable --now homelab-tracing.timer
docker compose --profile tracing stop $(docker compose --profile tracing config --services | grep '^beyla-')
```

To stop proxy export, remove the tracing Lua blocks and extra access log while retaining
the HTTPS redirect, validate Nginx and reload it. To stop worker export,
remove the Grafana tracing drop-in, reload systemd, restart worker Grafana
and disable the trace-forward socket. Revoke the dedicated authorized key
when retiring the worker permanently.

After disabling reconciliation, remove the Nextcloud drop-in at
`/etc/apache2/conf-enabled/homelab-trace.conf` inside the container
and run `apachectl -k graceful` to stop the additional access log.

## Application request logs

Run `ansible/request-logs.yml` after deploying the stacks. It builds an
ASP.NET listener using a pinned SDK image, then installs one application
at a time. To limit the rollout, pass a JSON list of Compose service names
as the `request_log_services` extra variable. Each changed service restarts.
The application containers mount a single immutable file read-only. The
generated `docker-compose.override.yml` files are local to the three projects.
Use normal Compose file discovery so these overrides remain active.

- Immich, n8n and Seerr subscribe to Node's HTTP response diagnostics.
- Jellyfin, Sonarr, Radarr, Lidarr and Prowlarr subscribe to ASP.NET request
  lifecycle events. The assembly targets .NET 6 for compatibility with Sonarr.
- Bazarr uses the Flask request completion signal.
- qBittorrent uses the proxy access log when accessed via OpenResty.
  Database traffic is represented by client spans in Tempo.

The listeners emit a separate `request_complete` line carrying a trace ID
and HTTP status. They use the incoming W3C trace context. They do not
rewrite existing log lines or add identifiers to background jobs. Requests
that bypass the proxy and have no trace context produce no extra entry.
Trace IDs are correlation keys only. Direct clients can supply their own.

Find the application record in Loki with a query such as
`{container="immich_server"} |= "request_complete trace_id="`.
A trace link resolves only when the corresponding trace was retained.
The rollout's direct health probes use synthetic identifiers and can run
before Beyla has reattached.

The installer checks readiness before replacing a container, then verifies
a fresh ID, the status code and NUL-free recent logs. If validation fails,
it restores the previous override and recreates the affected service.
Other successful services keep their configuration. An unmanaged override
or conflicting runtime option stops the rollout before deployment. For
manual removal, delete only the service's entry from the managed override,
run `docker compose up -d --no-deps SERVICE` in that project and run
`systemctl start homelab-tracing.service`.
