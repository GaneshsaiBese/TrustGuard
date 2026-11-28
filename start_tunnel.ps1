param(
    [string]$TunnelId = "tidy-cat-wv87q66.inc1",
    [switch]$NewTunnel
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$devtunnel = Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Packages\Microsoft.devtunnel_Microsoft.Winget.Source_8wekyb3d8bbwe\devtunnel.exe"
if (-not (Test-Path $devtunnel)) {
    $command = Get-Command devtunnel.exe -ErrorAction SilentlyContinue
    if ($command) {
        $devtunnel = $command.Source
    } else {
        throw "Microsoft Dev Tunnels CLI was not found. Install it or add devtunnel.exe to PATH."
    }
}

try {
    $response = Invoke-WebRequest -Uri "http://127.0.0.1:3000" -UseBasicParsing -TimeoutSec 5
    if ($response.StatusCode -lt 200 -or $response.StatusCode -ge 400) {
        throw "HTTP status $($response.StatusCode)"
    }
} catch {
    throw "TrustGuard is not responding on port 3000. Start the app first (for Docker, run 'docker compose up -d'). Details: $($_.Exception.Message)"
}

& $devtunnel user show
if ($LASTEXITCODE -ne 0) {
    & $devtunnel user login --github --use-device-code-auth
    if ($LASTEXITCODE -ne 0) {
        throw "Dev Tunnels sign-in did not complete."
    }
}

if ($NewTunnel) {
    & $devtunnel host -p 3000 --protocol http --description "Hexaware TrustGuard private demo"
} else {
    & $devtunnel host $TunnelId -p 3000 --protocol http --description "Hexaware TrustGuard private demo"
}
