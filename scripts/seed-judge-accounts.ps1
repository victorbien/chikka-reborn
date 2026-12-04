<#
.SYNOPSIS
  Prompts for the judge account details and runs app.tools.judge_accounts.

.DESCRIPTION
  Reads SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY and DATABASE_URL from backend\.env (or -EnvFile),
  asks for the backend URL and the three judge logins, and runs the tool with the backend virtual
  environment. Nothing is written to disk. Secrets are never printed. The values exist only in this
  process and are removed when it ends.

  Default is a dry run. Add -Apply to make the changes.

.EXAMPLE
  scripts\seed-judge-accounts.ps1            # dry run
  scripts\seed-judge-accounts.ps1 -Apply     # create or refresh the accounts
#>
param(
    [switch]$Apply,
    [string]$EnvFile = "backend\.env"
)

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$backend = Join-Path $root "backend"
$python = Join-Path $backend ".venv\Scripts\python.exe"
$envPath = if ([IO.Path]::IsPathRooted($EnvFile)) { $EnvFile } else { Join-Path $root $EnvFile }

if (-not (Test-Path $python)) {
    throw "Backend virtual environment not found at $python. Run scripts\setup.ps1 first."
}
if (-not (Test-Path $envPath)) {
    throw "Env file not found: $envPath"
}

function Read-DotEnv([string]$Path) {
    $values = @{}
    foreach ($line in Get-Content $Path) {
        if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$') {
            $value = $Matches[2]
            if ($value -match '^"(.*)"$' -or $value -match "^'(.*)'$") { $value = $Matches[1] }
            $values[$Matches[1]] = $value
        }
    }
    return $values
}

function Read-Secret([string]$Prompt) {
    $secure = Read-Host -Prompt $Prompt -AsSecureString
    $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
}

$fromFile = Read-DotEnv $envPath
foreach ($name in "SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY", "DATABASE_URL") {
    if (-not $fromFile[$name]) { throw "$name is missing in $envPath" }
}

$supabaseHost = ([Uri]$fromFile["SUPABASE_URL"]).Host
Write-Host ""
Write-Host "Supabase project in $envPath : $supabaseHost"
Write-Host "Mode: $(if ($Apply) { 'APPLY (changes the database)' } else { 'dry run (changes nothing)' })"
$confirmed = Read-Host "Is that the project you mean to seed? (yes/no)"
if ($confirmed -ne "yes") { Write-Host "Stopped."; exit 1 }

$names = @(
    "API_BASE_URL", "SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY", "DATABASE_URL",
    "JUDGE_USER1_EMAIL", "JUDGE_USER1_PASSWORD", "JUDGE_USER2_EMAIL", "JUDGE_USER2_PASSWORD",
    "JUDGE_ADMIN_EMAIL", "JUDGE_ADMIN_PASSWORD"
)

try {
    $api = Read-Host "Backend URL running in simulation mode [http://localhost:8000]"
    if (-not $api) { $api = "http://localhost:8000" }
    $env:API_BASE_URL = $api
    $env:SUPABASE_URL = $fromFile["SUPABASE_URL"]
    $env:SUPABASE_SERVICE_ROLE_KEY = $fromFile["SUPABASE_SERVICE_ROLE_KEY"]
    $env:DATABASE_URL = $fromFile["DATABASE_URL"]

    $env:JUDGE_USER1_EMAIL = Read-Host "Judge One email"
    $env:JUDGE_USER1_PASSWORD = Read-Secret "Judge One password (12+ characters)"
    $env:JUDGE_USER2_EMAIL = Read-Host "Judge Two email"
    $env:JUDGE_USER2_PASSWORD = Read-Secret "Judge Two password (12+ characters, different)"
    $env:JUDGE_ADMIN_EMAIL = Read-Host "Judge Admin email"
    $env:JUDGE_ADMIN_PASSWORD = Read-Secret "Judge Admin password (12+ characters, different)"

    Push-Location $backend
    try {
        $arguments = @("-m", "app.tools.judge_accounts")
        if ($Apply) { $arguments += "--yes" }
        & $python @arguments
        exit $LASTEXITCODE
    }
    finally { Pop-Location }
}
finally {
    foreach ($name in $names) { Remove-Item "Env:$name" -ErrorAction SilentlyContinue }
}
