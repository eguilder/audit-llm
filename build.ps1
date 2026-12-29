#requires -Version 5.1
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) {
        python -m venv .venv
        if ($LASTEXITCODE) { throw 'Could not create virtual environment.' }
    }
    & $python -m pip install --disable-pip-version-check -r requirements.txt
    if ($LASTEXITCODE) { throw 'Could not install build dependencies.' }
    $null = New-Item -ItemType Directory -Force -Path build
    & $python -c "from PySide6.QtWidgets import QApplication; from theme import logo; app=QApplication([]); assert logo(256).pixmap(256).save('build/app.ico')"
    if ($LASTEXITCODE) { throw 'Could not generate icon.' }
    & $python -m PyInstaller --noconfirm --onedir --windowed --log-level WARN --name 'Model Inventory' `
        --icon build/app.ico --add-data 'scan.ps1;.' --add-data 'Inventory-AIModels.ps1;.' app.py
    if ($LASTEXITCODE) { throw 'Build failed.' }
    $exe = (Resolve-Path -LiteralPath 'dist\Model Inventory\Model Inventory.exe').Path
    $link = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $PSScriptRoot 'Model Inventory.lnk'))
    $link.TargetPath = $exe
    $link.WorkingDirectory = Split-Path $exe
    $link.Save()
    Write-Host "Built $exe"
} finally {
    Pop-Location
}
