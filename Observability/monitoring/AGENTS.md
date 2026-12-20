# Monitoring Stack Guidelines

Read the [workspace guide](../AGENTS.md) first. This project provisions local
Prometheus and Grafana; Jaeger is managed separately.

## Structure

- `compose.yaml`: images, loopback ports, mounts and named volumes.
- `prometheus.yml`: five-second scrape of `host.docker.internal:8003/metrics`.
- `grafana/provisioning/`: default Prometheus datasource and file dashboard provider.
- `grafana/dashboards/`: provisioned workflow dashboard JSON.
- `start.ps1`: local password creation and Compose startup.

## Commands

From `Observability`, `./monitoring/start.ps1` starts the stack. For an
authorized running stack, use:

```powershell
docker compose --env-file monitoring/.env -f monitoring/compose.yaml config --quiet
docker compose --env-file monitoring/.env -f monitoring/compose.yaml exec -T prometheus promtool check config /etc/prometheus/prometheus.yml
docker compose --env-file monitoring/.env -f monitoring/compose.yaml stop
```

`config --quiet` validates without printing expanded credentials. These
container checks are separate from the Python completion gate; state explicitly
when Docker or a running stack is unavailable. See [README.md](README.md).

## Configuration Invariants

Keep published ports bound to `127.0.0.1`: Grafana 3000 and Prometheus 9090.
Preserve the datasource UID, dashboard references, scrape job label and
read-only provisioning mounts when changing queries or panels.

The private `monitoring/.env` stores a generated Grafana password; never print
or commit it. `.env.example` contains only a placeholder. Reuse existing
credentials and named data volumes; changing the env value does not reset an
initialized Grafana password. Do not remove volumes to troubleshoot a dashboard.
Keep this configuration separate from the application's shared `.env`.
Do not add identifying metric labels, raw request text, or external exports
without an explicit application requirement.
