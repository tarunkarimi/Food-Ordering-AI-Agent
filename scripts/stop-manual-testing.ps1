[CmdletBinding()]
param([switch]$StopDatabase)
$ErrorActionPreference = 'Stop'
$StateFile = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Temp\foodai-manual-test\processes.json'
if (Test-Path $StateFile) {
  $owned = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($StateFile))
  if ($owned -isnot [array]) { $owned = @($owned) }
  Write-Host "Checking $($owned.Count) recorded manual service process(es)."
  $allStopped = $true
  foreach ($entry in $owned) {
    $process = Get-CimInstance Win32_Process -Filter "ProcessId = $($entry.Id)" -ErrorAction SilentlyContinue
    Write-Host "Recorded $($entry.Name) PID $($entry.Id); live=$([bool]$process)."
    if ($null -eq $process) { continue }
    $expectedLauncher = if ($entry.Name -eq 'frontend') { $entry.RepositoryPath } else { [IO.Path]::GetFullPath($entry.Executable) }
    $launcherMatches = $process.CommandLine.IndexOf($expectedLauncher, [StringComparison]::OrdinalIgnoreCase) -ge 0
    $commandMatches = $process.CommandLine.IndexOf($entry.ExpectedCommand, [StringComparison]::OrdinalIgnoreCase) -ge 0
    $repoMatches = $process.CommandLine.IndexOf($entry.RepositoryPath, [StringComparison]::OrdinalIgnoreCase) -ge 0
    if (-not ($launcherMatches -and $commandMatches -and $repoMatches)) {
      $allStopped = $false
      Write-Warning "PID $($entry.Id) no longer matches the recorded $($entry.Name) launcher identity; it was left running."
      continue
    }
    Write-Host "Stopping recorded $($entry.Name) process tree ($($entry.Id))."
    & taskkill.exe /PID $entry.Id /T /F
    if ($LASTEXITCODE -ne 0) { $allStopped = $false; Write-Warning "Recorded $($entry.Name) process tree could not be stopped."; continue }
    Wait-Process -Id $entry.Id -Timeout 8 -ErrorAction SilentlyContinue
    if (Get-CimInstance Win32_Process -Filter "ProcessId = $($entry.Id)" -ErrorAction SilentlyContinue) { $allStopped = $false }
  }
  if ($allStopped) { Remove-Item -LiteralPath $StateFile }
  else { throw 'Some manual service processes remain; ownership state was preserved for a safe retry.' }
}
if ($StopDatabase) { & (Join-Path $PSScriptRoot 'test-postgres.ps1') -Action Stop }
Write-Host 'Stopped only recorded manual-test services. The disposable database remains running unless -StopDatabase was supplied.'
