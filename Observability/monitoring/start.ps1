$ErrorActionPreference = "Stop"
$localEnvPath = Join-Path $PSScriptRoot ".env"
$composePath = Join-Path $PSScriptRoot "compose.yaml"

if (-not (Test-Path -LiteralPath $localEnvPath)) {
    $existingGrafanaVolume = docker volume ls --filter "name=^observability-monitoring-grafana-data$" --format "{{.Name}}"
    if ($LASTEXITCODE -ne 0) { throw "Start Docker Desktop before running this script." }
    if ($existingGrafanaVolume) {
        throw "Grafana data already exists. Restore monitoring/.env to retain the matching login credentials."
    }
    $passwordBytes = New-Object byte[] 32
    $generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $generator.GetBytes($passwordBytes) } finally { $generator.Dispose() }
    $adminPassword = [BitConverter]::ToString($passwordBytes).Replace("-", "")
    Set-Content -LiteralPath $localEnvPath -Value "GRAFANA_ADMIN_PASSWORD=$adminPassword" -Encoding ascii
    Write-Output "Created private Grafana credentials in monitoring/.env."
}

docker compose --env-file $localEnvPath -f $composePath config --quiet
if ($LASTEXITCODE -ne 0) { throw "Monitoring Compose configuration is invalid." }
docker compose --env-file $localEnvPath -f $composePath up -d
if ($LASTEXITCODE -ne 0) { throw "Monitoring services could not be started." }
Write-Output "Grafana: http://localhost:3000/d/leave-workflow-overview/leave-workflow-overview"
Write-Output "Prometheus: http://localhost:9090"
Write-Output "Grafana username: admin. Password: GRAFANA_ADMIN_PASSWORD in monitoring/.env."
