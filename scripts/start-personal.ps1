$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

$EnvFile = Join-Path (Get-Location) ".env.personal"
$Template = Join-Path (Get-Location) ".env.personal.example"

function New-SecretHex([int]$Bytes = 32) {
    $Buffer = New-Object byte[] $Bytes
    $Generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $Generator.GetBytes($Buffer) } finally { $Generator.Dispose() }
    return ([BitConverter]::ToString($Buffer) -replace "-", "").ToLowerInvariant()
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "Docker CLI was not found. Install and start Docker Desktop, then rerun this script."
}

if (-not (Test-Path $EnvFile)) {
    if (-not (Test-Path $Template)) { throw ".env.personal.example is missing." }
    $Content = Get-Content $Template -Raw
    $Content = $Content.Replace("CHANGE-ME-postgres-admin-password", (New-SecretHex))
    $Content = $Content.Replace("CHANGE-ME-api-db-password", (New-SecretHex))
    $Content = $Content.Replace("CHANGE-ME-worker-db-password", (New-SecretHex))
    $Content = $Content.Replace("CHANGE-ME-at-least-32-random-bytes", (New-SecretHex))
    [System.IO.File]::WriteAllText($EnvFile, $Content, [System.Text.Encoding]::ASCII)
    Write-Host "Created .env.personal with unique local secrets. Keep this file private."
}

$Compose = @("compose", "--env-file", ".env.personal", "-f", "docker-compose.yml", "-f", "docker-compose.personal.yml")
& docker @Compose config --quiet
if ($LASTEXITCODE -ne 0) { throw "Docker Compose configuration validation failed." }

Write-Host "Starting PostgreSQL..."
& docker @Compose up -d db
if ($LASTEXITCODE -ne 0) { throw "PostgreSQL failed to start." }

Write-Host "Applying database migrations..."
& docker @Compose --profile ops run --rm migrate
if ($LASTEXITCODE -ne 0) { throw "Database migration failed. Application services were not started." }

Write-Host "Building and starting the personal application..."
& docker @Compose up -d --build api worker render-worker automation-worker web mailpit
if ($LASTEXITCODE -ne 0) { throw "Application services failed to start." }

function Wait-LocalService([string]$Service, [string[]]$Command, [string]$Label) {
    for ($Attempt = 1; $Attempt -le 18; $Attempt++) {
        & docker @Compose exec -T $Service @Command *> $null
        if ($LASTEXITCODE -eq 0) {
            Write-Host "$Label is ready."
            return
        }
        Start-Sleep -Seconds 5
    }
    throw "$Label did not become ready within 90 seconds. Inspect container logs with: docker compose --env-file .env.personal -f docker-compose.yml -f docker-compose.personal.yml logs $Service"
}

Write-Host "Waiting for application health checks..."
Wait-LocalService "api" @("python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=3)") "API"
Wait-LocalService "web" @("wget", "-qO-", "http://127.0.0.1:8080/") "Dashboard"

Write-Host ""
Write-Host "Personal stack startup and health checks completed."
& docker @Compose ps
if ($LASTEXITCODE -ne 0) { throw "Could not read service status." }
Write-Host "Dashboard: http://localhost:8080"
Write-Host "API health: http://localhost:8000/health/ready"
Write-Host "Account verification inbox: http://localhost:8025 (local Mailpit)."
Write-Host "AI generation and YouTube publishing require their provider credentials."
Write-Host "Check service status with: docker compose --env-file .env.personal -f docker-compose.yml -f docker-compose.personal.yml ps"
