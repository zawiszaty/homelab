# HTTP tracing pilot

Tempo and Alloy run on the NAS on an internal Docker network. Grafana
provides the Tempo data source and the **HTTP traces** dashboard.
Tempo stores local blocks for seven days. Retention runs periodically
and does not impose a hard disk quota.

## Start the sensors

Run these commands in the deployed observability directory after both
application containers are running.

```sh
docker compose --profile tracing config -q
docker compose run --rm alloy validate /etc/alloy/config.alloy
docker compose --profile tracing up -d --force-recreate beyla-immich beyla-proxy
```

The optional sensors share the PID namespaces of the named target containers.
Recreate them after replacing a target or restarting its PID namespace.
Check both after a host reboot. Recreate Alloy after replacing its bind-mounted
configuration file. An atomic replacement can leave a running container
reading the old file.

Beyla needs elevated kernel and process access. The sensors have no Docker
socket, host PID namespace or published ports. Node.js and Java agent injection
are disabled. Missing namespace privileges can cause startup warnings or
errors during network discovery. Check that new traces arrive before
relying on coverage.

## Check trace delivery

In Grafana Explore, select Tempo and search over the last hour.

```traceql
{resource.service.name = "reverse-proxy"} && {resource.service.name = "immich"}
```

A request carrying a W3C traceparent header was visible in both services
under one trace ID. Requests without that header can produce independent
traces. The first panel only lists traces seen in both services.

Alloy samples 10% by trace ID. It replaces span names, clears status
messages and limits span and resource attributes to protocol metadata
and service names. The receiver is for the local sensors only. Review
events, links and scope metadata before adding other producers.

To stop collection without deleting stored traces, run
`docker compose --profile tracing rm -sf beyla-immich beyla-proxy`.
