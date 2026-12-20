# Local workflow monitoring

Prometheus scrapes the existing FastAPI application's `/metrics` endpoint every
five seconds. Grafana uses that data for the provisioned **Leave Workflow
Overview** dashboard. This stack runs independently of the application and Jaeger.

## Start

Keep Docker Desktop and the workflow API on port 8003 running. From
`Observability`, run:

```powershell
.\monitoring\start.ps1
```

The script generates a random Grafana admin password in `monitoring/.env` on
first startup. That file is ignored by Git; `.env.example` contains only a
template. Existing credentials and Docker volumes are retained on later starts.
The shared application `.env` is not used by these containers.

- Dashboard: http://localhost:3000/d/leave-workflow-overview/leave-workflow-overview
- Prometheus: http://localhost:9090
- Scrape target status: http://localhost:9090/targets
- Grafana username: `admin`.
- Grafana password: `GRAFANA_ADMIN_PASSWORD` in the local `monitoring/.env` file.

Both published ports bind to `127.0.0.1`. Prometheus reaches the Windows-hosted
API through Docker Desktop's `host.docker.internal:8003`; Grafana reaches
Prometheus at `http://prometheus:9090` on the Compose network. The API can keep
its existing loopback binding.

## Dashboard

The seven panels show scrape health, active requests, business ineligibility,
final workflow statuses, request rate, technical-error rate, and p50/p95 workflow
execution duration by operation. Queries select `job="leave-workflow-api"`.

The dashboard refreshes every five seconds and initially shows the last 30
minutes in the browser's timezone. Rates need at least two scrapes. Duration
panels show **No data** until workflows generate histogram observations; no
workflow or leave submission is automatically triggered by this setup.
Outcome counters are labelled **since API start** because application counters
reset when the API process restarts. Scrapes themselves do not increase request
counts. Dashboard JSON and data-source provisioning are managed in this folder;
copy the dashboard in Grafana if you want to experiment with UI changes.

## Validate and stop

```powershell
docker compose --env-file monitoring/.env -f monitoring/compose.yaml config --quiet
docker compose --env-file monitoring/.env -f monitoring/compose.yaml exec -T prometheus promtool check config /etc/prometheus/prometheus.yml
docker compose --env-file monitoring/.env -f monitoring/compose.yaml ps
docker compose --env-file monitoring/.env -f monitoring/compose.yaml stop
```

Prometheus retains seven days of samples in
`observability-monitoring-prometheus-data`. Grafana stores its database in
`observability-monitoring-grafana-data`. Stopping or removing the containers
keeps those volumes. Keep the private credential file with the existing Grafana
volume; changing its password value does not reset an initialized Grafana login.
No alert rules, external plugins, or Grafana Cloud configuration are installed.
