$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

if (Test-Path -LiteralPath '.venv\Scripts\python.exe') {
    & '.venv\Scripts\python.exe' app.py
} else {
    Write-Host 'Brak środowiska PIM. Najpierw uruchom install-pim.ps1.' -ForegroundColor Yellow
    exit 1
}
