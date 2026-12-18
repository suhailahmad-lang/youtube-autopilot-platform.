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

Write-Host ""
Write-Host "Personal stack startup command completed."
Write-Host "Dashboard: http://localhost:8080"
Write-Host "API health: http://localhost:8000/health/ready"
Write-Host "Account registration requires a working SMTP relay in .env.personal."
Write-Host "AI generation and YouTube publishing require their provider credentials."
Write-Host "Check service status with: docker compose --env-file .env.personal -f docker-compose.yml -f docker-compose.personal.yml ps"
