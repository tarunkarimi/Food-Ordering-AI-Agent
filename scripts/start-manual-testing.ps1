[CmdletBinding()]
param(
  [SecureString]$ManualPasswordSecure
)
$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Backend = Join-Path $Root 'backend'
$Menu = Join-Path $Root 'menu-backend'
$Frontend = Join-Path $Root 'frontend'
$Python = Join-Path $Backend '.venv\Scripts\python.exe'
$Local = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Temp\foodai-manual-test'
$StateFile = Join-Path $Local 'processes.json'
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw 'Docker Desktop and its CLI are required.' }
if (-not (Test-Path $Python) -or -not (Test-Path (Join-Path $Frontend 'node_modules'))) { throw 'Install backend and frontend dependencies first; see docs/manual-testing-guide.md.' }
if (Test-Path $StateFile) { throw "Manual services already have a state file. Run scripts/stop-manual-testing.ps1 first." }
New-Item -ItemType Directory -Path $Local -Force | Out-Null
if ($null -eq $ManualPasswordSecure) {
  $ManualPasswordSecure = Read-Host 'Enter a temporary synthetic-account password (12+ characters; not stored)' -AsSecureString
}
$Ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($ManualPasswordSecure)
try { $ManualPassword = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($Ptr) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($Ptr) }
if ($ManualPassword.Length -lt 12) { throw 'Password must contain at least 12 characters.' }
& (Join-Path $PSScriptRoot 'test-postgres.ps1') -Action Start
& (Join-Path $PSScriptRoot 'test-postgres.ps1') -Action Verify
$testPostgresScript = Join-Path $PSScriptRoot 'test-postgres.ps1'
. $testPostgresScript
$PostgresPassword = Get-LocalPassword
$escapedPassword = [Uri]::EscapeDataString($PostgresPassword)
$Db = "postgresql+psycopg://food_ordering_test_user:${escapedPassword}@127.0.0.1:55432/food_ordering_ci"
$Random = New-Object Security.Cryptography.RNGCryptoServiceProvider
$ApiBytes = New-Object byte[] 32; $JwtBytes = New-Object byte[] 48
$Random.GetBytes($ApiBytes); $Random.GetBytes($JwtBytes); $Random.Dispose()
$ApiKey = ([BitConverter]::ToString($ApiBytes)).Replace('-', '')
$Jwt = ([BitConverter]::ToString($JwtBytes)).Replace('-', '')
[Array]::Clear($ApiBytes, 0, $ApiBytes.Length); [Array]::Clear($JwtBytes, 0, $JwtBytes.Length)
$env:APP_ENV = 'development'; $env:PORT = '8001'; $env:MENU_BACKEND_URL = 'http://127.0.0.1:8002'
$env:MENU_SERVICE_API_KEY = $ApiKey; $env:FRONTEND_ORIGINS = 'http://127.0.0.1:5173,http://localhost:5173'
$env:DATABASE_URL = $Db; $env:MIGRATION_DATABASE_URL = $Db; $env:JWT_SECRET_KEY = $Jwt
$env:OTP_LOCAL_DELIVERY = 'true'; $env:LOCAL_OTP_LOGGING = 'false'
$env:FOODAI_OTP_MAILBOX_PATH = (Join-Path $Local 'otp-mailbox.json')
# Keep manual testing deterministic: do not inherit private SMTP/Twilio from a
# developer .env. Local mailbox delivery is the supported signup path here.
foreach ($name in @(
  'SMTP_HOST', 'SMTP_USERNAME', 'SMTP_PASSWORD', 'SMTP_FROM',
  'TWILIO_ACCOUNT_SID', 'TWILIO_AUTH_TOKEN', 'TWILIO_FROM_NUMBER'
)) { Remove-Item "Env:$name" -ErrorAction SilentlyContinue }
$env:SMTP_HOST = ''; $env:SMTP_USERNAME = ''; $env:SMTP_PASSWORD = ''; $env:SMTP_FROM = ''
$env:TWILIO_ACCOUNT_SID = ''; $env:TWILIO_AUTH_TOKEN = ''; $env:TWILIO_FROM_NUMBER = ''
# Prefer a real Google API key from process env or backend/.env so the assistant
# works locally. Never print the value. Treat disabled/placeholder markers as absent.
function Get-FoodAiGoogleApiKey {
  param([string]$Candidate)
  if (-not $Candidate) { return $null }
  $value = $Candidate.Trim().Trim('"').Trim("'")
  if ($value.Length -lt 20) { return $null }
  if ($value -match '(?i)disabled|changeme|replace-with|your-key|placeholder|local-manual-testing') { return $null }
  return $value
}
$googleKey = Get-FoodAiGoogleApiKey $env:GOOGLE_API_KEY
if (-not $googleKey) {
  $envFile = Join-Path $Backend '.env'
  if (Test-Path -LiteralPath $envFile) {
    foreach ($line in [IO.File]::ReadAllLines($envFile)) {
      if ($line -match '^\s*GOOGLE_API_KEY=(.*)$') {
        $googleKey = Get-FoodAiGoogleApiKey $Matches[1]
        break
      }
    }
  }
}
if ($googleKey) {
  $env:GOOGLE_API_KEY = $googleKey
  if (-not $env:FOODAI_GEMINI_MODEL) { $env:FOODAI_GEMINI_MODEL = 'gemini-3.8-flash' }
  Write-Host 'Food assistant: GOOGLE_API_KEY loaded for local AI chat.'
} else {
  $env:GOOGLE_API_KEY = 'local-manual-testing-ai-disabled'
  Write-Host 'Food assistant: GOOGLE_API_KEY unavailable; browse/cart/checkout still work.'
}
$googleKey = $null
Push-Location $Backend
try { & (Join-Path $Backend '.venv\Scripts\alembic.exe') upgrade head; if ($LASTEXITCODE) { throw 'Backend migration failed.' } } finally { Pop-Location }
$env:MENU_DATABASE_URL = $Db; $env:MENU_MIGRATION_DATABASE_URL = $Db; $env:MENU_SERVICE_API_KEY = $ApiKey; $env:PORT = '8002'
# Local deterministic payments (no Razorpay sandbox keys required).
$env:PAYMENT_PROVIDER = 'test'; $env:PAYMENT_MODE = 'test'
Push-Location $Menu
try { & $Python -m alembic upgrade head; if ($LASTEXITCODE) { throw 'Menu migration failed.' }; $env:FOODAI_ALLOW_LOCAL_CATALOG_SEED = '1'; & $Python 'seed_local_catalog.py'; if ($LASTEXITCODE) { throw 'Catalog fixture seed failed.' } } finally { Pop-Location }
$env:PORT = '8001'; $env:FOODAI_ALLOW_MANUAL_SEED = '1'; $env:FOODAI_MANUAL_TEST_PASSWORD = $ManualPassword
try { & $Python (Join-Path $Backend 'scripts\seed_manual_testing.py'); if ($LASTEXITCODE) { throw 'Synthetic account seed failed.' } } finally { Remove-Item Env:FOODAI_MANUAL_TEST_PASSWORD -ErrorAction SilentlyContinue; $ManualPassword = $null }
$specs = @(
  @{Name='backend'; File=$Python; Args='-m uvicorn src.main:app --host 127.0.0.1 --port 8001'; Cwd=$Backend},
  @{Name='menu'; File=$Python; Args='-m uvicorn main:app --host 127.0.0.1 --port 8002'; Cwd=$Menu},
  @{Name='frontend'; File=(Get-Command node.exe -ErrorAction Stop).Source; Args=((Join-Path $Frontend 'node_modules\vite\bin\vite.js') + ' --host 127.0.0.1'); Cwd=$Frontend}
)
$env:VITE_MENU_API_URL = '/menu-api'; $env:VITE_AI_API_URL = ''; $env:VITE_RESTAURANT_SUBDOMAIN = 'test'
$owned = @()
foreach ($item in $specs) {
  $out = Join-Path $Local ($item.Name + '.out.log'); $err = Join-Path $Local ($item.Name + '.err.log')
  $p = Start-Process -FilePath $item.File -ArgumentList $item.Args -WorkingDirectory $item.Cwd -WindowStyle Hidden -PassThru -RedirectStandardOutput $out -RedirectStandardError $err
  $owned += [pscustomobject]@{ Name=$item.Name; Id=$p.Id; Executable=$item.File; WorkingDirectory=$item.Cwd; RepositoryPath=$Root; ExpectedCommand=$item.Args }
}
$owned | ConvertTo-Json | Set-Content -LiteralPath $StateFile -Encoding utf8
foreach ($url in @('http://127.0.0.1:8001/health','http://127.0.0.1:8002/health','http://127.0.0.1:5173/')) {
  $ready = $false
  for ($i=0; $i -lt 45; $i++) { try { $null = Invoke-WebRequest -Uri $url -TimeoutSec 2 -UseBasicParsing; $ready = $true; break } catch { Start-Sleep -Seconds 1 } }
  if (-not $ready) { throw "Service readiness failed at $url. Inspect logs in $Local and run scripts/stop-manual-testing.ps1." }
}
Write-Host 'Manual environment ready:' -ForegroundColor Green
Write-Host 'Frontend: http://127.0.0.1:5173'
Write-Host 'Backend health/readiness: http://127.0.0.1:8001/health and /ready'
Write-Host 'Menu health/readiness: http://127.0.0.1:8002/health and /ready'
Write-Host 'Synthetic accounts: manual-customer, manual-restaurant, manual-grocery, manual-delivery, manual-admin @ example.test'
Write-Host 'Use the password entered above. External notifications are disabled; payments use deterministic test mode.'
Write-Host "Local signup OTP mailbox (development only): $env:FOODAI_OTP_MAILBOX_PATH"
$PostgresPassword = $null
