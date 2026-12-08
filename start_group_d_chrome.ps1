$ErrorActionPreference = "Stop"

$profile = "C:\pw-cdp-profile"
New-Item -ItemType Directory -Force -Path $profile | Out-Null

$candidates = @(
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "$env:ProgramFiles(x86)\Google\Chrome\Application\chrome.exe",
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
)

$chrome = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1

if (-not $chrome) {
    throw "Google Chrome was not found. Please check the installation path."
}

Write-Host "Starting test Chrome..."
Write-Host "Profile directory: $profile"
Write-Host "Debug endpoint: http://127.0.0.1:9222"

Start-Process -FilePath $chrome -ArgumentList @(
    "--remote-debugging-port=9222",
    "--remote-debugging-address=127.0.0.1",
    "--user-data-dir=$profile"
)

Write-Host ""
Write-Host "Keep the Chrome window open."
Write-Host "Then run: py .\manage.py collect_login_states --keep-open"
