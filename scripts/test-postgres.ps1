[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [ValidateSet("Start", "Status", "Verify", "RunDbTests", "RunBrowserTests", "RunSmoke", "Stop")]
    [string]$Action = "Status",
    [string]$PlaywrightGrep = "",
    [string]$PlaywrightOutput = "test-results-batch12-complete",
    [switch]$FullBackendSuite
)

$ErrorActionPreference = "Stop"
$ProjectName = "food-ordering-test-db"
$ContainerName = "food-ordering-test-postgres"
$DatabaseName = "food_ordering_ci"
$MigrationDatabaseName = "food_ordering_migration_ci"
$DatabaseUser = "food_ordering_test_user"
$Port = 55432
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$ComposeFile = Join-Path $Root "docker-compose.test-postgres.yml"
# Anchor credentials to the user's standard LocalAppData temp directory.
# Do not derive this path from process TEMP: test harnesses may override TEMP.
$LocalAppData = [Environment]::GetFolderPath([Environment+SpecialFolder]::LocalApplicationData)
$EnvDirectory = Join-Path $LocalAppData "Temp\food-ordering-ai-test-postgres"
$EnvFile = Join-Path $EnvDirectory "compose.env"
$BackendDirectory = Join-Path $Root "backend"
$BackendPython = Join-Path $BackendDirectory ".venv\Scripts\python.exe"
$BackendAlembic = Join-Path $BackendDirectory ".venv\Scripts\alembic.exe"
$CredentialHelper = Join-Path $BackendDirectory "scripts\verify_local_test_postgres.py"
$MigrationDatabaseHelper = Join-Path $BackendDirectory "scripts\prepare_migration_test_database.py"

function Assert-DockerReady {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw "Docker CLI is unavailable. Install/start Docker Desktop before using this local database helper."
    }
    & docker info --format "{{.ServerVersion}}" *> $null
    if ($LASTEXITCODE -ne 0) {
        throw "Docker Desktop is not running or is unavailable. No database action was performed."
    }
}

function Assert-ImageCached {
    & docker image inspect postgres:16 *> $null
    if ($LASTEXITCODE -ne 0) {
        throw "The postgres:16 image is not cached. This helper will not download it automatically; check disk space, then pull it yourself if appropriate."
    }
}

function Invoke-DockerRead([string[]]$Arguments) {
    $output = & docker @Arguments 2>$null
    $script:DockerExitCode = $LASTEXITCODE
    return $output
}

function Invoke-DockerCompose([string[]]$Arguments) {
    & docker compose --project-name $ProjectName --file $ComposeFile --env-file $EnvFile @Arguments
    $script:DockerExitCode = $LASTEXITCODE
}

function Invoke-Icacls([string[]]$Arguments) {
    & icacls.exe @Arguments *> $null
    return $LASTEXITCODE
}

function Set-PrivateCredentialAcl([string]$Path, [switch]$Directory) {
    $identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
    if ($null -eq $identity.User) {
        throw "The current Windows user identity could not be verified; credential permissions were not changed."
    }
    $sid = $identity.User.Value
    $targetGrant = if ($Directory) { "*${sid}:(OI)(CI)F" } else { "*${sid}:F" }

    # icacls changes the DACL without requesting the SeSecurityPrivilege that
    # Set-Acl may demand in restricted Windows tokens. Inheritance is removed
    # before granting the current SID. Every external command is checked.
    $aclExitCode = Invoke-Icacls @($Path, "/inheritance:r")
    if ($aclExitCode -ne 0) {
        throw "Credential permissions could not be restricted with the current Windows identity."
    }

    $beforeGrant = Get-Acl -LiteralPath $Path -ErrorAction Stop
    $otherSids = @($beforeGrant.Access | ForEach-Object {
        try { $_.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]).Value }
        catch { $null }
    } | Where-Object { $_ -and $_ -ne $sid } | Sort-Object -Unique)
    foreach ($otherSid in $otherSids) {
        $aclExitCode = Invoke-Icacls @($Path, "/remove:g", "*$otherSid")
        if ($aclExitCode -ne 0) {
            throw "Credential permissions could not be restricted to the current Windows user."
        }
        $aclExitCode = Invoke-Icacls @($Path, "/remove:d", "*$otherSid")
        if ($aclExitCode -ne 0) {
            throw "Credential permissions could not be restricted to the current Windows user."
        }
    }
    $aclExitCode = Invoke-Icacls @($Path, "/remove:d", "*$sid")
    if ($aclExitCode -ne 0) {
        throw "Credential permissions could not be restricted to the current Windows user."
    }
    $aclExitCode = Invoke-Icacls @($Path, "/grant:r", $targetGrant)
    if ($aclExitCode -ne 0) {
        throw "Credential permissions could not be restricted to the current Windows user."
    }

    $verified = Get-Acl -LiteralPath $Path -ErrorAction Stop
    $accessRules = @($verified.Access)
    $verifiedSids = @($accessRules | ForEach-Object {
        try { $_.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]).Value }
        catch { "unresolved" }
    })
    $hasOnlyCurrentUserFullControl = (
        $accessRules.Count -eq 1 -and
        $verifiedSids.Count -eq 1 -and
        $verifiedSids[0] -eq $sid -and
        $accessRules[0].AccessControlType -eq [System.Security.AccessControl.AccessControlType]::Allow -and
        $accessRules[0].FileSystemRights -band [System.Security.AccessControl.FileSystemRights]::FullControl
    )
    if (-not $verified.AreAccessRulesProtected -or -not $hasOnlyCurrentUserFullControl) {
        throw "The local PostgreSQL credential path could not be restricted to the current Windows user."
    }
}

function New-LocalPasswordFile {
    if (Test-Path -LiteralPath $EnvFile) {
        $null = Get-LocalPassword
        return
    }
    $legacyEnvFile = Join-Path $env:TEMP "food-ordering-ai-test-postgres\compose.env"
    if ([IO.Path]::GetFullPath($legacyEnvFile) -ne [IO.Path]::GetFullPath($EnvFile) -and
        (Test-Path -LiteralPath $legacyEnvFile)) {
        throw "A credential file exists under a different TEMP path; no replacement credential was generated."
    }
    New-Item -ItemType Directory -Path $EnvDirectory -Force | Out-Null
    Set-PrivateCredentialAcl -Path $EnvDirectory -Directory
    $bytes = New-Object byte[] 32
    $generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $generator.GetBytes($bytes) } finally { $generator.Dispose() }
    $password = [BitConverter]::ToString($bytes).Replace("-", "").ToLowerInvariant()
    $contents = "POSTGRES_TEST_PASSWORD=$password`n"
    try {
        $stream = [System.IO.File]::Open(
            $EnvFile,
            [System.IO.FileMode]::CreateNew,
            [System.IO.FileAccess]::Write,
            [System.IO.FileShare]::None
        )
        try {
            $writer = [System.IO.StreamWriter]::new($stream, [System.Text.UTF8Encoding]::new($false))
            try { $writer.Write($contents); $writer.Flush() }
            finally { $writer.Dispose() }
        } finally {
            if ($null -ne $stream) { $stream.Dispose() }
        }
        Set-PrivateCredentialAcl -Path $EnvFile
    } finally {
        $password = $null
        $contents = $null
        [Array]::Clear($bytes, 0, $bytes.Length)
    }
}

function Get-LocalPassword {
    if (-not (Test-Path -LiteralPath $EnvFile)) {
        throw "The local disposable database credential file is missing."
    }
    Set-PrivateCredentialAcl -Path $EnvDirectory -Directory
    Set-PrivateCredentialAcl -Path $EnvFile
    $lines = [System.IO.File]::ReadAllLines($EnvFile)
    if ($lines.Count -ne 1 -or $lines[0] -notmatch '^POSTGRES_TEST_PASSWORD=([0-9a-f]{64})$') {
        throw "The local disposable database credential file is invalid; no database action was performed."
    }
    return $Matches[1]
}

function Invoke-TestCompose([string[]]$Arguments) {
    # Process environment normally overrides Compose's --env-file values.
    # The private file is this helper's single source of truth.
    $hadProcessPassword = Test-Path Env:POSTGRES_TEST_PASSWORD
    $priorProcessPassword = $env:POSTGRES_TEST_PASSWORD
    try {
        Remove-Item Env:POSTGRES_TEST_PASSWORD -ErrorAction SilentlyContinue
        Invoke-DockerCompose $Arguments
        if ($script:DockerExitCode -ne 0) { throw "Docker Compose operation failed with exit code $script:DockerExitCode." }
    } finally {
        if ($hadProcessPassword) { $env:POSTGRES_TEST_PASSWORD = $priorProcessPassword }
        else { Remove-Item Env:POSTGRES_TEST_PASSWORD -ErrorAction SilentlyContinue }
        $priorProcessPassword = $null
    }
}

function Get-TestContainerSnapshot {
    $labelsJson = Invoke-DockerRead @("inspect", "--format", '{{json .Config.Labels}}', $ContainerName)
    if ($script:DockerExitCode -ne 0 -or -not $labelsJson) {
        throw "The expected test container is missing or is not owned by this project's dedicated Compose stack."
    }
    try {
        $labels = $labelsJson | ConvertFrom-Json -ErrorAction Stop
    } catch {
        throw "The expected test container is missing or is not owned by this project's dedicated Compose stack."
    }
    if ($labels.'com.docker.compose.project' -ne $ProjectName) {
        throw "The expected test container is missing or is not owned by this project's dedicated Compose stack."
    }
    if ($labels.'com.docker.compose.service' -ne "postgres" -or
        $labels.'com.food-ordering-ai.purpose' -ne "disposable-test-database") {
        throw "The expected test container is missing or is not marked as this project's disposable PostgreSQL service."
    }
    $name = Invoke-DockerRead @("inspect", "--format", '{{.Name}}', $ContainerName)
    if ($script:DockerExitCode -ne 0 -or $name.TrimStart("/") -ne $ContainerName) {
        throw "The container identity check failed; no database action was performed."
    }
    $bindingsJson = Invoke-DockerRead @("inspect", "--format", '{{json .HostConfig.PortBindings}}', $ContainerName)
    if ($script:DockerExitCode -ne 0 -or -not $bindingsJson) {
        throw "The container port-binding identity check failed; no database action was performed."
    }
    try { $bindings = $bindingsJson | ConvertFrom-Json -ErrorAction Stop } catch {
        throw "The container port-binding identity check failed; no database action was performed."
    }
    $postgresBindings = $bindings.PSObject.Properties['5432/tcp'].Value
    if ($null -eq $postgresBindings -or $postgresBindings.Count -ne 1 -or
        $postgresBindings[0].HostIp -ne "127.0.0.1" -or
        $postgresBindings[0].HostPort -ne [string]$Port) {
        throw "The expected PostgreSQL container is not bound only to the designated loopback test port."
    }
    $containerId = Invoke-DockerRead @("inspect", "--format", '{{.Id}}', $ContainerName)
    if ($script:DockerExitCode -ne 0 -or -not $containerId) {
        throw "The container ID could not be verified; no database action was performed."
    }
    $mountsJson = Invoke-DockerRead @("inspect", "--format", '{{json .Mounts}}', $ContainerName)
    if ($script:DockerExitCode -ne 0 -or -not $mountsJson) {
        throw "The PostgreSQL data volume could not be verified; no database action was performed."
    }
    try { $mounts = @($mountsJson | ConvertFrom-Json -ErrorAction Stop) } catch {
        throw "The PostgreSQL data volume could not be verified; no database action was performed."
    }
    $dataMounts = @($mounts | Where-Object {
        $_.Type -eq "volume" -and $_.Destination -eq "/var/lib/postgresql/data" -and $_.Name
    })
    if ($dataMounts.Count -ne 1) {
        throw "The container does not have exactly one identifiable PostgreSQL data volume."
    }
    $running = Invoke-DockerRead @("inspect", "--format", '{{.State.Running}}', $ContainerName)
    if ($script:DockerExitCode -ne 0) {
        throw "The container running state could not be verified."
    }
    $health = Invoke-DockerRead @("inspect", "--format", '{{.State.Health.Status}}', $ContainerName)
    if ($script:DockerExitCode -ne 0) {
        throw "The container health state could not be verified."
    }
    return [pscustomobject]@{
        ContainerId = $containerId.Trim()
        VolumeId = [string]$dataMounts[0].Name
        Running = [string]$running -eq "true"
        Health = [string]$health
    }
}

function Assert-OwnedContainer {
    return Get-TestContainerSnapshot
}

function Assert-SameContainerSnapshot($Before, $After) {
    if ($Before.ContainerId -ne $After.ContainerId) {
        throw "The PostgreSQL container ID changed during the operation; stopping safely."
    }
    if ($Before.VolumeId -ne $After.VolumeId) {
        throw "The PostgreSQL data volume ID changed during the operation; stopping safely."
    }
}

function Start-TestDatabase {
    Assert-DockerReady
    New-LocalPasswordFile
    $existingId = Invoke-DockerRead @("inspect", "--format", '{{.Id}}', $ContainerName)
    $hadExisting = $script:DockerExitCode -eq 0 -and -not [string]::IsNullOrWhiteSpace([string]$existingId)
    $before = $null
    if ($hadExisting) { $before = Assert-OwnedContainer }
    if ($hadExisting) {
        # Never ask Compose to reconcile a known container: start the existing
        # object directly, which cannot recreate it or renew its anonymous volume.
        if (-not $before.Running) {
            $null = Invoke-DockerRead @("start", $ContainerName)
            if ($script:DockerExitCode -ne 0) {
                throw "The existing PostgreSQL container could not be started; its resources were not replaced."
            }
        }
    } else {
        # Compose is used only for first-time creation. It cannot recreate an
        # object because preflight confirmed the named container is absent.
        Assert-ImageCached
        Invoke-TestCompose @("up", "-d", "--wait", "--no-recreate")
    }

    $deadline = [DateTime]::UtcNow.AddSeconds(60)
    do {
        $health = Invoke-DockerRead @("inspect", "--format", '{{.State.Health.Status}}', $ContainerName)
        if ($script:DockerExitCode -ne 0) { throw "The PostgreSQL health state could not be read after startup." }
        if ($health -eq "healthy") { break }
        if ([DateTime]::UtcNow -ge $deadline) { throw "The designated PostgreSQL container did not become healthy." }
        Start-Sleep -Seconds 1
    } while ($true)

    $after = Assert-OwnedContainer
    if ($hadExisting) { Assert-SameContainerSnapshot $before $after }
    $script:LastStartSnapshot = $after
    Write-Output "Disposable PostgreSQL is healthy on loopback port $Port."
}

function Verify-TestDatabase {
    Assert-DockerReady
    Assert-OwnedContainer
    $health = Invoke-DockerRead @("inspect", "--format", '{{.State.Health.Status}}', $ContainerName)
    if ($script:DockerExitCode -ne 0 -or $health -ne "healthy") {
        throw "The designated local PostgreSQL container is not healthy."
    }
    $identity = Invoke-DockerRead @("exec", $ContainerName, "psql", "-XAt", "-v", "ON_ERROR_STOP=1", "-U", $DatabaseUser, "-d", $DatabaseName, "-c", "SELECT current_database() || '|' || current_user || '|' || current_setting('server_version_num')")
    if ($script:DockerExitCode -ne 0 -or $identity -notmatch "^food_ordering_ci\|food_ordering_test_user\|\d+$") {
        throw "Database identity verification failed; migrations and tests were not run."
    }
    $password = Get-LocalPassword
    $escapedPassword = [Uri]::EscapeDataString($password)
    $url = "postgresql+psycopg://${DatabaseUser}:${escapedPassword}@127.0.0.1:${Port}/${DatabaseName}"
    $hadUrl = Test-Path Env:TEST_DATABASE_URL
    $priorUrl = $env:TEST_DATABASE_URL
    $hadPassword = Test-Path Env:POSTGRES_TEST_PASSWORD
    $priorPassword = $env:POSTGRES_TEST_PASSWORD
    try {
        $env:TEST_DATABASE_URL = $url
        $env:POSTGRES_TEST_PASSWORD = $password
        & $BackendPython $CredentialHelper verify
        $authExit = $LASTEXITCODE
        if ($authExit -eq 2) {
            Write-Output "The owned disposable database volume has an older role password; reconciling only its dedicated test role."
            & $BackendPython $CredentialHelper reconcile
            if ($LASTEXITCODE -ne 0) { throw "Disposable test-role password reconciliation failed; migrations and tests were not run." }
            & $BackendPython $CredentialHelper verify
            if ($LASTEXITCODE -ne 0) { throw "TCP password authentication still fails after disposable role reconciliation." }
        } elseif ($authExit -ne 0) {
            throw "TCP authentication or database identity verification failed; migrations and tests were not run."
        }
        Write-Output "Verified disposable database identity and TCP password authentication."
    } finally {
        if ($hadUrl) { $env:TEST_DATABASE_URL = $priorUrl } else { Remove-Item Env:TEST_DATABASE_URL -ErrorAction SilentlyContinue }
        if ($hadPassword) { $env:POSTGRES_TEST_PASSWORD = $priorPassword } else { Remove-Item Env:POSTGRES_TEST_PASSWORD -ErrorAction SilentlyContinue }
        $password = $null
        $escapedPassword = $null
        $url = $null
        $priorUrl = $null
        $priorPassword = $null
    }
}

function Stop-TestDatabase {
    Assert-DockerReady
    $before = Assert-OwnedContainer
    if ($before.Running) {
        $null = Invoke-DockerRead @("stop", $ContainerName)
        if ($script:DockerExitCode -ne 0) { throw "The disposable PostgreSQL container could not be stopped." }
    }
    $after = Assert-OwnedContainer
    Assert-SameContainerSnapshot $before $after
    Write-Output "Disposable PostgreSQL stopped; its container and data volume remain intact."
}

function Restore-TestContainerState($OriginalSnapshot) {
    $current = Assert-OwnedContainer
    Assert-SameContainerSnapshot $OriginalSnapshot $current
    if ($OriginalSnapshot.Running -and -not $current.Running) {
        $null = Invoke-DockerRead @("start", $ContainerName)
        if ($script:DockerExitCode -ne 0) {
            throw "The original running state of the disposable PostgreSQL container could not be restored."
        }
    } elseif (-not $OriginalSnapshot.Running -and $current.Running) {
        $null = Invoke-DockerRead @("stop", $ContainerName)
        if ($script:DockerExitCode -ne 0) {
            throw "The original stopped state of the disposable PostgreSQL container could not be restored."
        }
    }
    $restored = Assert-OwnedContainer
    Assert-SameContainerSnapshot $OriginalSnapshot $restored
    if ($restored.Running -ne $OriginalSnapshot.Running) {
        throw "The disposable PostgreSQL running state was not restored."
    }
}

function Run-DatabaseTests {
    if (-not (Test-Path -LiteralPath $BackendPython) -or -not (Test-Path -LiteralPath $BackendAlembic) -or -not (Test-Path -LiteralPath $CredentialHelper)) {
        throw "The backend virtual environment is missing. Create it using backend/TESTING.md before running DB tests."
    }
    $initialSnapshot = Assert-OwnedContainer
    try {
        Start-TestDatabase
        Verify-TestDatabase
    } catch {
        Restore-TestContainerState $initialSnapshot
        throw
    }

    $password = Get-LocalPassword
    $escapedPassword = [Uri]::EscapeDataString($password)
    $url = "postgresql+psycopg://${DatabaseUser}:${escapedPassword}@127.0.0.1:${Port}/${DatabaseName}"
    $migrationUrl = "postgresql+psycopg://${DatabaseUser}:${escapedPassword}@127.0.0.1:${Port}/${MigrationDatabaseName}"
    $environmentNames = @(
        "CI", "DATABASE_URL", "MIGRATION_DATABASE_URL", "TEST_DATABASE_URL",
        "TEST_DATABASE_NAME", "TEST_DATABASE_CONFIRMATION", "POSTGRES_TEST_PASSWORD",
        "MENU_DATABASE_URL", "MENU_MIGRATION_DATABASE_URL", "MENU_TEST_DATABASE_NAME",
        "MENU_TEST_DATABASE_CONFIRMATION", "MENU_SERVICE_API_KEY", "JWT_SECRET_KEY",
        "GOOGLE_API_KEY", "BATCH12_MIGRATION_DATABASE_URL", "BATCH12_FULL_BACKEND_SUITE"
    )
    $savedEnvironment = @{}
    foreach ($name in $environmentNames) {
        $savedEnvironment[$name] = @{
            Exists = Test-Path "Env:$name"
            Value = [Environment]::GetEnvironmentVariable($name, "Process")
        }
    }
    try {
        $env:CI = "true"
        $env:DATABASE_URL = 'postgresql+psycopg://ci-config.invalid:5432/runtime_unused'
        $env:MIGRATION_DATABASE_URL = $url
        $env:TEST_DATABASE_URL = $url
        $env:TEST_DATABASE_NAME = $DatabaseName
        $env:TEST_DATABASE_CONFIRMATION = "I_ACKNOWLEDGE_TEST_DATABASE:$DatabaseName"
        $env:POSTGRES_TEST_PASSWORD = $password
        $env:MENU_DATABASE_URL = $url
        $env:MENU_MIGRATION_DATABASE_URL = $url
        $env:MENU_TEST_DATABASE_NAME = $DatabaseName
        $env:MENU_TEST_DATABASE_CONFIRMATION = "I_ACKNOWLEDGE_TEST_DATABASE:$DatabaseName"
        $env:MENU_SERVICE_API_KEY = "local-only-synthetic-menu-service-key-43"
        $env:JWT_SECRET_KEY = "local-only-synthetic-jwt-signing-key-43"
        $env:GOOGLE_API_KEY = "local-only-disabled-test-key"
        if ($FullBackendSuite) { $env:BATCH12_FULL_BACKEND_SUITE = "1" }
        else { Remove-Item Env:BATCH12_FULL_BACKEND_SUITE -ErrorAction SilentlyContinue }

        # Reversibility checks use a clean database in the verified disposable
        # service. Keep persisted integration evidence in food_ordering_ci.
        $env:BATCH12_MIGRATION_DATABASE_URL = $migrationUrl
        & $BackendPython $MigrationDatabaseHelper
        if ($LASTEXITCODE -ne 0) { throw "The isolated migration verification database could not be prepared." }

        Push-Location $BackendDirectory
        try {
        & $BackendAlembic upgrade head
        if ($LASTEXITCODE -ne 0) { throw "Main backend migration failed with exit code $LASTEXITCODE." }
        } finally { Pop-Location }

        $MenuDirectory = Join-Path $Root "menu-backend"
        Push-Location $MenuDirectory
        try {
        & $BackendAlembic upgrade head
        if ($LASTEXITCODE -ne 0) { throw "Menu backend migration failed with exit code $LASTEXITCODE." }
        } finally { Pop-Location }

        $env:MIGRATION_DATABASE_URL = $migrationUrl
        $env:MENU_MIGRATION_DATABASE_URL = $migrationUrl

        Push-Location $BackendDirectory
        try {
        & $BackendAlembic upgrade head
        if ($LASTEXITCODE -ne 0) { throw "Isolated backend migration upgrade failed with exit code $LASTEXITCODE." }
        & $BackendAlembic downgrade 0025_substitution_preference
        if ($LASTEXITCODE -ne 0) { throw "Backend Batch 12 migration downgrade failed with exit code $LASTEXITCODE." }
        & $BackendAlembic upgrade head
        if ($LASTEXITCODE -ne 0) { throw "Backend Batch 12 migration re-upgrade failed with exit code $LASTEXITCODE." }
        & $BackendAlembic downgrade 0024_delivery_ops
        if ($LASTEXITCODE -ne 0) { throw "Backend substitution migration downgrade failed with exit code $LASTEXITCODE." }
        & $BackendAlembic upgrade head
        if ($LASTEXITCODE -ne 0) { throw "Backend substitution migration re-upgrade failed with exit code $LASTEXITCODE." }
        } finally { Pop-Location }

        Push-Location $MenuDirectory
        try {
        & $BackendAlembic upgrade head
        if ($LASTEXITCODE -ne 0) { throw "Isolated menu migration upgrade failed with exit code $LASTEXITCODE." }
        & $BackendAlembic downgrade 0011_sub_audit_expiry
        if ($LASTEXITCODE -ne 0) { throw "Menu Batch 12 migration downgrade failed with exit code $LASTEXITCODE." }
        & $BackendAlembic upgrade head
        if ($LASTEXITCODE -ne 0) { throw "Menu Batch 12 migration re-upgrade failed with exit code $LASTEXITCODE." }
        & $BackendAlembic downgrade 0010_substitution_workflow
        if ($LASTEXITCODE -ne 0) { throw "Menu substitution migration downgrade failed with exit code $LASTEXITCODE." }
        & $BackendAlembic upgrade head
        if ($LASTEXITCODE -ne 0) { throw "Menu substitution migration re-upgrade failed with exit code $LASTEXITCODE." }
        } finally { Pop-Location }
        $env:MIGRATION_DATABASE_URL = $url
        $env:MENU_MIGRATION_DATABASE_URL = $url

    $DatabaseTestFiles = @(
        "tests/test_ai_memory_integration.py",
        "tests/test_ai_memory_persistence_regressions.py",
        "tests/test_cart_validation_unit.py",
        "tests/test_chat_cart_service.py",
        "tests/test_chat_delivery_address.py",
        "tests/test_customer_engagement_api.py",
        "tests/test_customer_operations_batch16.py",
        "tests/test_auth_me.py",
        "tests/test_operations_api.py",
        "tests/test_operations_service.py",
        "tests/test_promotions_service.py",
        "tests/test_promotions_api.py",
        "tests/test_chat_agent_service.py",
        "tests/test_order_tools.py",
        "tests/test_cart_tools.py",
        "tests/test_cart_repository.py",
        "tests/test_authenticated_cart.py",
        "tests/test_authenticated_checkout.py",
        "tests/test_ai_cart_persistence.py",
        "tests/test_order_lifecycle_integration.py",
        "tests/test_delivery_operations_batch12.py",
        "tests/test_grocery_substitution_contract_batch12.py",
        "tests/test_authenticated_order_cancellation.py",
        "tests/test_authenticated_persistence_regressions.py"
    )
        Push-Location $BackendDirectory
        try {
        if ($FullBackendSuite) {
            & $BackendPython -m pytest -p no:cacheprovider -q --no-showlocals
        } else {
            & $BackendPython -m pytest -p no:cacheprovider @DatabaseTestFiles -q --no-showlocals
        }
        if ($LASTEXITCODE -ne 0) { throw "Backend PostgreSQL integration tests failed with exit code $LASTEXITCODE." }
        } finally { Pop-Location }

        Push-Location $MenuDirectory
        try {
        & $BackendPython -m pytest -p no:cacheprovider -q --ignore=test_order_storage_integration.py --no-showlocals
        if ($LASTEXITCODE -ne 0) { throw "Menu backend API/unit tests failed with exit code $LASTEXITCODE." }
        & $BackendPython -m pytest -p no:cacheprovider test_order_storage_integration.py -q --no-showlocals
        if ($LASTEXITCODE -ne 0) { throw "Menu PostgreSQL integration tests failed with exit code $LASTEXITCODE." }
        } finally { Pop-Location }
        Write-Output "Disposable PostgreSQL migrations and selected real persistence integrations passed."
    } finally {
        $identityCheckFailed = $false
        try {
            Restore-TestContainerState $initialSnapshot
        } catch {
            $identityCheckFailed = $true
        }
        foreach ($name in $environmentNames) {
            $saved = $savedEnvironment[$name]
            if ($saved.Exists) { [Environment]::SetEnvironmentVariable($name, $saved.Value, "Process") }
            else { Remove-Item "Env:$name" -ErrorAction SilentlyContinue }
        }
        $url = $null
        $migrationUrl = $null
        $password = $null
        $escapedPassword = $null
        $savedEnvironment.Clear()
        if ($identityCheckFailed) {
            throw "The PostgreSQL container or data volume identity changed during RunDbTests; environment variables were restored."
        }
    }
}

function Run-BrowserTests {
    param([switch]$SmokeOnly)
    $snapshot = Assert-OwnedContainer
    if (-not $snapshot.Running) { throw "The verified disposable PostgreSQL service is not running." }
    Verify-TestDatabase

    $password = Get-LocalPassword
    $escapedPassword = [Uri]::EscapeDataString($password)
    $url = "postgresql+psycopg://${DatabaseUser}:${escapedPassword}@127.0.0.1:${Port}/${DatabaseName}"
    $names = @("APP_ENV", "DATABASE_URL", "MIGRATION_DATABASE_URL", "TEST_DATABASE_URL", "TEST_DATABASE_NAME", "TEST_DATABASE_CONFIRMATION", "POSTGRES_TEST_PASSWORD", "MENU_DATABASE_URL", "MENU_MIGRATION_DATABASE_URL", "MENU_TEST_DATABASE_NAME", "MENU_TEST_DATABASE_CONFIRMATION", "MENU_SERVICE_API_KEY", "MENU_BACKEND_URL", "JWT_SECRET_KEY", "GOOGLE_API_KEY", "PORT", "FOODAI_TEST_PROVIDER", "VITE_MENU_API_URL", "VITE_AI_API_URL", "VITE_RESTAURANT_SUBDOMAIN", "FOODAI_SMOKE_FRONTEND_URL", "FOODAI_SMOKE_BACKEND_URL", "FOODAI_SMOKE_MENU_URL")
    $saved = @{}
    foreach ($name in $names) { $saved[$name] = @{ Exists = Test-Path "Env:$name"; Value = [Environment]::GetEnvironmentVariable($name, "Process") } }
    $backendProcess = $null
    $menuProcess = $null
    $frontendProcess = $null
    $logDirectory = Join-Path ([IO.Path]::GetTempPath()) "food-ordering-batch12-browser-services"
    New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
    $backendOut = Join-Path $logDirectory "backend.out.log"
    $backendErr = Join-Path $logDirectory "backend.err.log"
    $menuOut = Join-Path $logDirectory "menu.out.log"
    $menuErr = Join-Path $logDirectory "menu.err.log"
    try {
        $env:APP_ENV = "test"
        $env:DATABASE_URL = $url
        $env:MIGRATION_DATABASE_URL = $url
        $env:TEST_DATABASE_URL = $url
        $env:TEST_DATABASE_NAME = $DatabaseName
        $env:TEST_DATABASE_CONFIRMATION = "I_ACKNOWLEDGE_TEST_DATABASE:$DatabaseName"
        $env:POSTGRES_TEST_PASSWORD = $password
        $env:MENU_DATABASE_URL = $url
        $env:MENU_BACKEND_URL = "http://127.0.0.1:8002"
        $env:MENU_TEST_DATABASE_NAME = $DatabaseName
        $env:MENU_TEST_DATABASE_CONFIRMATION = "I_ACKNOWLEDGE_TEST_DATABASE:$DatabaseName"
        $env:MENU_SERVICE_API_KEY = "local-only-synthetic-menu-service-key-43"
        $env:JWT_SECRET_KEY = "local-only-synthetic-jwt-signing-key-43"
        $env:GOOGLE_API_KEY = "local-only-disabled-test-key"
        $env:FOODAI_TEST_PROVIDER = "deterministic"
        $env:VITE_MENU_API_URL = "/menu-api"
        $env:VITE_AI_API_URL = ""
        $env:VITE_RESTAURANT_SUBDOMAIN = "test"
        $env:PORT = "8001"

        Push-Location $BackendDirectory
        try {
            & $BackendAlembic upgrade head
            if ($LASTEXITCODE -ne 0) { throw "Backend schema is not migrated for browser tests." }
            $env:DATABASE_URL = 'postgresql+psycopg://ci-config.invalid:5432/runtime_unused'
            $null = & $BackendPython scripts/provision_e2e_user.py
            if ($LASTEXITCODE -ne 0) { throw "Disposable browser identities could not be provisioned." }
            $env:DATABASE_URL = $url
            $backendProcess = Start-Process -FilePath $BackendPython -ArgumentList @("-m", "uvicorn", "src.main:app", "--host", "127.0.0.1", "--port", "8001") -WorkingDirectory $BackendDirectory -WindowStyle Hidden -PassThru -RedirectStandardOutput $backendOut -RedirectStandardError $backendErr
        } finally { Pop-Location }

        $menuDirectory = Join-Path $Root "menu-backend"
        Push-Location $menuDirectory
        try {
            $env:MENU_MIGRATION_DATABASE_URL = $url
            & $BackendAlembic upgrade head
            if ($LASTEXITCODE -ne 0) { throw "Menu schema is not migrated for browser tests." }
            $env:PORT = "8002"
            $menuProcess = Start-Process -FilePath $BackendPython -ArgumentList @("main.py") -WorkingDirectory $menuDirectory -WindowStyle Hidden -PassThru -RedirectStandardOutput $menuOut -RedirectStandardError $menuErr
        } finally { Pop-Location }

        foreach ($endpoint in @("http://127.0.0.1:8001/ready", "http://127.0.0.1:8002/ready")) {
            $ready = $false
            for ($attempt = 0; $attempt -lt 90; $attempt++) {
                $request = [System.Net.WebRequest]::Create($endpoint)
                $request.Timeout = 2000
                try {
                    $response = $request.GetResponse()
                    $ready = $true
                    $response.Close()
                    break
                } catch { Start-Sleep -Milliseconds 500 }
            }
            if (-not $ready) { throw "A local service did not become healthy at $endpoint." }
        }

        $frontendDirectory = Join-Path $Root "frontend"
        $frontendOut = Join-Path $logDirectory "frontend-smoke.out.log"
        $frontendErr = Join-Path $logDirectory "frontend-smoke.err.log"
        $frontendProcess = Start-Process -FilePath "node.exe" -ArgumentList @("node_modules/vite/bin/vite.js", "--host", "127.0.0.1") -WorkingDirectory $frontendDirectory -WindowStyle Hidden -PassThru -RedirectStandardOutput $frontendOut -RedirectStandardError $frontendErr
        $frontendReady = $false
        for ($attempt = 0; $attempt -lt 90; $attempt++) {
            try {
                $response = Invoke-WebRequest -Uri "http://127.0.0.1:5173/" -TimeoutSec 2 -UseBasicParsing
                if ($response.StatusCode -eq 200) { $frontendReady = $true; break }
            } catch { Start-Sleep -Milliseconds 500 }
        }
        if (-not $frontendReady) { throw "Local frontend did not become available for deployment smoke verification." }
        $env:FOODAI_SMOKE_FRONTEND_URL = "http://127.0.0.1:5173"
        $env:FOODAI_SMOKE_BACKEND_URL = "http://127.0.0.1:8001"
        $env:FOODAI_SMOKE_MENU_URL = "http://127.0.0.1:8002"
        & $BackendPython (Join-Path $Root "scripts\deployment_smoke.py")
        if ($LASTEXITCODE -ne 0) { throw "Local read-only deployment smoke verification failed." }
        if ($SmokeOnly) { return }

        Push-Location (Join-Path $Root "frontend")
        try {
            $playwrightArguments = @("exec", "--", "playwright", "test", "--reporter=line", "--output=$PlaywrightOutput")
            if ($PlaywrightGrep) { $playwrightArguments += @("--grep", $PlaywrightGrep) }
            & npm.cmd @playwrightArguments
            if ($LASTEXITCODE -ne 0) { throw "The full frontend Playwright suite failed with exit code $LASTEXITCODE." }
        } finally { Pop-Location }
    } finally {
        foreach ($process in @($frontendProcess, $menuProcess, $backendProcess)) {
            if ($null -ne $process) {
                $current = Get-Process -Id $process.Id -ErrorAction SilentlyContinue
                if ($null -ne $current) { Stop-Process -Id $process.Id -ErrorAction SilentlyContinue }
            }
        }
        foreach ($name in $names) {
            if ($saved[$name].Exists) { [Environment]::SetEnvironmentVariable($name, $saved[$name].Value, "Process") }
            else { Remove-Item "Env:$name" -ErrorAction SilentlyContinue }
        }
        $password = $null
        $url = $null
        $escapedPassword = $null
        $saved.Clear()
    }
}

if ($MyInvocation.InvocationName -ne '.') {
switch ($Action) {
    "Start" { Start-TestDatabase }
    "Status" {
        Assert-DockerReady
        & docker ps --filter "name=^/$ContainerName$" --format "{{.Names}} {{.Status}}"
        if ($LASTEXITCODE -ne 0) { throw "Unable to read Docker container status." }
    }
    "Verify" { Verify-TestDatabase }
    "RunDbTests" { Run-DatabaseTests }
    "RunBrowserTests" { Run-BrowserTests }
    "RunSmoke" { Run-BrowserTests -SmokeOnly }
    "Stop" {
        Stop-TestDatabase
    }
}
}
