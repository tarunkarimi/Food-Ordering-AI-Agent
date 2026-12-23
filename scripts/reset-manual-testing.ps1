[CmdletBinding(SupportsShouldProcess=$true, ConfirmImpact='High')]
param([switch]$ConfirmReset)
$ErrorActionPreference = 'Stop'
if (-not $ConfirmReset) { throw 'Reset refused. Review the target and rerun with -ConfirmReset -Confirm.' }
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Python = Join-Path $Root 'backend\.venv\Scripts\python.exe'
$testPostgresScript = Join-Path $PSScriptRoot 'test-postgres.ps1'
. $testPostgresScript
$PostgresPassword = Get-LocalPassword
$escapedPassword = [Uri]::EscapeDataString($PostgresPassword)
$Db = "postgresql+psycopg://food_ordering_test_user:${escapedPassword}@127.0.0.1:55432/food_ordering_ci"
if (-not $PSCmdlet.ShouldProcess('food_ordering_ci on 127.0.0.1:55432 (repository-labeled disposable container)', 'Drop application schemas and reapply migrations')) { return }
$identity = & docker inspect --format '{{json .Config.Labels}}|{{.Name}}|{{.State.Health.Status}}|{{json .HostConfig.PortBindings}}' food-ordering-test-postgres
if ($LASTEXITCODE) { throw 'Cannot verify designated disposable PostgreSQL container.' }
$parts = $identity -split '\|', 4
try {
  $labels = $parts[0] | ConvertFrom-Json
  $bindings = ($parts[3] | ConvertFrom-Json).'5432/tcp'
  $verified = ($parts[1] -eq '/food-ordering-test-postgres' -and
    $parts[2] -eq 'healthy' -and
    $labels.'com.docker.compose.project' -eq 'food-ordering-test-db' -and
    $labels.'com.docker.compose.service' -eq 'postgres' -and
    $labels.'com.food-ordering-ai.purpose' -eq 'disposable-test-database' -and
    @($bindings).Count -eq 1 -and $bindings[0].HostIp -eq '127.0.0.1' -and $bindings[0].HostPort -eq '55432')
} catch { $verified = $false }
if (-not $verified) { throw 'Disposable container name, labels, health or loopback port did not match; refusing reset.' }
$databaseIdentity = & docker exec food-ordering-test-postgres psql -XAt -v ON_ERROR_STOP=1 -U food_ordering_test_user -d food_ordering_ci -c "SELECT current_database() || '|' || current_user"
if ($LASTEXITCODE -ne 0 -or $databaseIdentity -ne 'food_ordering_ci|food_ordering_test_user') { throw 'Connected PostgreSQL database/user identity did not match the approved disposable target; refusing reset.' }
$env:DATABASE_URL=$Db; $env:MIGRATION_DATABASE_URL=$Db
Push-Location (Join-Path $Root 'backend')
try { & (Join-Path $Root 'backend\.venv\Scripts\alembic.exe') downgrade base; if ($LASTEXITCODE) { throw 'Backend downgrade failed; no further action taken.' }; & (Join-Path $Root 'backend\.venv\Scripts\alembic.exe') upgrade head; if ($LASTEXITCODE) { throw 'Backend migration restore failed.' } } finally { Pop-Location }
$env:MENU_DATABASE_URL=$Db; $env:MENU_MIGRATION_DATABASE_URL=$Db
Push-Location (Join-Path $Root 'menu-backend')
try { & $Python -m alembic downgrade base; if ($LASTEXITCODE) { throw 'Menu downgrade failed; no further action taken.' }; & $Python -m alembic upgrade head; if ($LASTEXITCODE) { throw 'Menu migration restore failed.' } } finally { Pop-Location }
$PostgresPassword = $null; $escapedPassword = $null; $Db = $null
Write-Host 'Disposable database application schemas reset. No repository files or test artifacts were removed.'
