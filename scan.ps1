#requires -Version 5.1
param([Parameter(Mandatory)][string]$ReportDir)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
try {
    $options = Get-Content -LiteralPath (Join-Path $ReportDir 'options.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    $arguments = @{ ReportDir = $ReportDir }
    foreach ($key in 'ComfyRoot','ExtraModelPath','HuggingFaceRoot','OpenWebUIRoot','UnslothRoot','OllamaRoot') {
        if ($options.$key) { $arguments[$key] = [string[]]$options.$key }
    }
    if ($options.NoOllama) { $arguments.NoOllama = $true }
    & (Join-Path $PSScriptRoot 'Inventory-AIModels.ps1') @arguments | Out-Null
} catch {
    [Console]::Error.WriteLine(($_ | Out-String))
    exit 1
}
