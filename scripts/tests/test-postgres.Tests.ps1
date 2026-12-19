$scriptPath = Join-Path (Split-Path $PSScriptRoot -Parent) "test-postgres.ps1"
. $scriptPath -Action Status

Describe "PostgreSQL test infrastructure safeguards" {
    BeforeEach {
        $script:baseline = [pscustomobject]@{ ContainerId = "container-a"; VolumeId = "volume-a"; Running = $true; Health = "healthy" }
        $script:composeArgs = @()
        $script:composeExitCode = 0
    }

    It "preserves existing container and volume during startup" {
        Mock Assert-DockerReady {}
        Mock Assert-ImageCached {}
        Mock New-LocalPasswordFile {}
        Mock Invoke-DockerRead {
            $script:DockerExitCode = 0
            if ($Arguments -contains "{{.State.Health.Status}}") { return "healthy" }
            return "container-a"
        }
        Mock Assert-OwnedContainer { return $script:baseline }
        Mock Invoke-DockerCompose {
            $script:composeArgs = $Arguments
            $script:DockerExitCode = 0
        }

        Start-TestDatabase | Out-Null

        $script:composeArgs.Count | Should Be 0
        $script:LastStartSnapshot.ContainerId | Should Be "container-a"
        $script:LastStartSnapshot.VolumeId | Should Be "volume-a"
        Assert-MockCalled Assert-OwnedContainer -Times 2
        Assert-MockCalled Invoke-DockerCompose -Times 0
    }

    It "starts a stopped existing container directly without Compose" {
        $script:baseline.Running = $false
        $script:startCallCount = 0
        Mock Assert-DockerReady {}
        Mock Assert-ImageCached {}
        Mock New-LocalPasswordFile {}
        Mock Invoke-DockerRead {
            if ($Arguments.Count -eq 2 -and $Arguments[0] -eq "start") { $script:startCallCount++ }
            $script:DockerExitCode = 0
            if ($Arguments -contains "{{.State.Health.Status}}") { return "healthy" }
            if ($Arguments -contains "{{.Id}}") { return "container-a" }
            return "food-ordering-test-postgres"
        }
        Mock Assert-OwnedContainer { return $script:baseline }
        Mock Invoke-DockerCompose { throw "Compose must not be invoked for an existing container" }

        Start-TestDatabase | Out-Null

        $script:startCallCount | Should Be 1
        Assert-MockCalled Invoke-DockerCompose -Times 0
    }

    It "detects a changed container ID" {
        $changed = [pscustomobject]@{ ContainerId = "container-b"; VolumeId = "volume-a" }
        { Assert-SameContainerSnapshot $script:baseline $changed } | Should Throw
    }

    It "detects a changed volume ID" {
        $changed = [pscustomobject]@{ ContainerId = "container-a"; VolumeId = "volume-b" }
        { Assert-SameContainerSnapshot $script:baseline $changed } | Should Throw
    }

    It "rejects a container ownership mismatch" {
        Mock Invoke-DockerRead {
            $script:DockerExitCode = 0
            return '{"com.docker.compose.project":"other","com.docker.compose.service":"postgres","com.food-ordering-ai.purpose":"disposable-test-database"}'
        }

        { Get-TestContainerSnapshot } | Should Throw
    }

    It "captures the mounted anonymous data volume without relying on volume labels" {
        Mock Invoke-DockerRead {
            $script:DockerExitCode = 0
            switch ($Arguments[2]) {
                '{{json .Config.Labels}}' {
                    return '{"com.docker.compose.project":"food-ordering-test-db","com.docker.compose.service":"postgres","com.food-ordering-ai.purpose":"disposable-test-database"}'
                }
                '{{.Name}}' { return "/food-ordering-test-postgres" }
                '{{json .HostConfig.PortBindings}}' {
                    return '{"5432/tcp":[{"HostIp":"127.0.0.1","HostPort":"55432"}]}'
                }
                '{{.Id}}' { return "container-id-a" }
                '{{json .Mounts}}' {
                    return '[{"Type":"volume","Name":"anonymous-volume-a","Destination":"/var/lib/postgresql/data"}]'
                }
                '{{.State.Running}}' { return "true" }
                '{{.State.Health.Status}}' { return "healthy" }
                default { throw "Unexpected Docker inspection in test." }
            }
        }

        $snapshot = Get-TestContainerSnapshot

        $snapshot.ContainerId | Should Be "container-id-a"
        $snapshot.VolumeId | Should Be "anonymous-volume-a"
    }

    It "uses safe Compose flags only when creating a missing container" {
        $script:composeArgs = @()
        $script:createdSnapshot = [pscustomobject]@{ ContainerId = "container-new"; VolumeId = "volume-new"; Running = $true; Health = "healthy" }
        Mock Assert-DockerReady {}
        Mock Assert-ImageCached {}
        Mock New-LocalPasswordFile {}
        Mock Invoke-DockerRead {
            if ($Arguments -contains "{{.State.Health.Status}}") {
                $script:DockerExitCode = 0
                return "healthy"
            }
            $script:DockerExitCode = 1
            return ""
        }
        Mock Invoke-DockerCompose {
            $script:composeArgs = $Arguments
            $script:DockerExitCode = 0
        }
        Mock Assert-OwnedContainer { return $script:createdSnapshot }

        Start-TestDatabase | Out-Null

        $script:composeArgs[0] | Should Be "up"
        ($script:composeArgs -contains "--no-recreate") | Should Be $true
        ($script:composeArgs -contains "--renew-anon-volumes") | Should Be $false
        ($script:composeArgs -contains "-V") | Should Be $false
    }

    It "stops after a Compose startup failure" {
        Mock Assert-DockerReady {}
        Mock Assert-ImageCached {}
        Mock New-LocalPasswordFile {}
        Mock Invoke-DockerRead { $script:DockerExitCode = 1; return "" }
        Mock Invoke-DockerCompose { $script:DockerExitCode = 1 }

        { Start-TestDatabase } | Should Throw
        Assert-MockCalled Invoke-DockerCompose -Times 1
    }

    It "stops without replacing the container or volume" {
        $script:snapshotCalls = 0
        Mock Assert-DockerReady {}
        Mock Assert-OwnedContainer {
            $script:snapshotCalls++
            return $script:baseline
        }
        Mock Invoke-DockerRead {
            $script:DockerExitCode = 0
            return "food-ordering-test-postgres"
        }

        Stop-TestDatabase | Out-Null

        $script:snapshotCalls | Should Be 2
        Assert-MockCalled Invoke-DockerRead -Times 1
    }

    It "restricts a scratch credential file and verifies its ACL" {
        $directory = Join-Path $env:TEMP ("foodai-acl-test-" + [guid]::NewGuid().ToString("N"))
        $path = Join-Path $directory "compose.env"
        try {
            New-Item -ItemType Directory -Path $directory | Out-Null
            Set-PrivateCredentialAcl -Path $directory -Directory
            [System.IO.File]::WriteAllText($path, "synthetic")
            Set-PrivateCredentialAcl -Path $path
            $directoryAcl = Get-Acl -LiteralPath $directory
            $acl = Get-Acl -LiteralPath $path
            $directoryAcl.AreAccessRulesProtected | Should Be $true
            @($directoryAcl.Access).Count | Should Be 1
            $acl.AreAccessRulesProtected | Should Be $true
            @($acl.Access).Count | Should Be 1
        } finally {
            if (Test-Path -LiteralPath $directory) { Remove-Item -LiteralPath $directory -Recurse -Force }
        }
    }

    It "fails closed when ACL modification fails" {
        $path = Join-Path $env:TEMP ("foodai-acl-fail-" + [guid]::NewGuid().ToString("N"))
        try {
            [System.IO.File]::WriteAllText($path, "synthetic")
            Mock Invoke-Icacls { return 1 }
            { Set-PrivateCredentialAcl -Path $path } | Should Throw
        } finally {
            if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Force }
        }
    }

    It "preserves an existing credential file" {
        $directory = Join-Path $env:TEMP ("foodai-credential-preserve-" + [guid]::NewGuid().ToString("N"))
        $originalDirectory = $script:EnvDirectory
        $originalFile = $script:EnvFile
        $script:EnvDirectory = $directory
        $script:EnvFile = Join-Path $directory "compose.env"
        New-Item -ItemType Directory -Path $directory | Out-Null
        $expected = "POSTGRES_TEST_PASSWORD=" + ("a" * 64) + "`n"
        [System.IO.File]::WriteAllText($script:EnvFile, $expected)
        try {
            Mock Get-LocalPassword { return ("a" * 64) }
            New-LocalPasswordFile
            [System.IO.File]::ReadAllText($script:EnvFile) | Should Be $expected
        } finally {
            Remove-Item -LiteralPath $directory -Recurse -Force
            $script:EnvDirectory = $originalDirectory
            $script:EnvFile = $originalFile
        }
    }

    It "anchors the credential path independently from process TEMP" {
        $originalTemp = $env:TEMP
        try {
            $env:TEMP = Join-Path $env:TEMP "synthetic-temp-override"
            $expectedRoot = Join-Path ([Environment]::GetFolderPath([Environment+SpecialFolder]::LocalApplicationData)) "Temp\food-ordering-ai-test-postgres"
            $script:EnvDirectory | Should Be $expectedRoot
            $script:EnvDirectory.StartsWith($env:TEMP, [StringComparison]::OrdinalIgnoreCase) | Should Be $false
        } finally {
            $env:TEMP = $originalTemp
        }
    }

    It "restores the caller password environment after Compose success and failure" {
        $script:hadPriorPassword = Test-Path Env:POSTGRES_TEST_PASSWORD
        $script:priorPassword = $env:POSTGRES_TEST_PASSWORD
        try {
            $env:POSTGRES_TEST_PASSWORD = "caller-sentinel"
            Mock Invoke-DockerCompose {
                $script:sawMaskedPassword = -not (Test-Path Env:POSTGRES_TEST_PASSWORD)
                $script:DockerExitCode = $script:composeExitCode
            }

            Invoke-TestCompose @("up", "-d", "--no-recreate")
            $env:POSTGRES_TEST_PASSWORD | Should Be "caller-sentinel"
            $script:sawMaskedPassword | Should Be $true

            $script:composeExitCode = 1
            { Invoke-TestCompose @("up", "-d", "--no-recreate") } | Should Throw
            $env:POSTGRES_TEST_PASSWORD | Should Be "caller-sentinel"
        } finally {
            if ($script:hadPriorPassword) { $env:POSTGRES_TEST_PASSWORD = $script:priorPassword }
            else { Remove-Item Env:POSTGRES_TEST_PASSWORD -ErrorAction SilentlyContinue }
        }
    }
}
