$paths = @(
    "D:\Ollama"
    "D:\OpenWebUI"
    "$env:USERPROFILE\.ollama"
    "$env:USERPROFILE\.cache"
    "$env:USERPROFILE\.unsloth"
    "$env:USERPROFILE\.open-webui"
    "$env:USERPROFILE\Documents\ComfyUI"
    "$env:LOCALAPPDATA\Ollama"
    "$env:LOCALAPPDATA\OpenWebUI"
    "$env:LOCALAPPDATA\Open WebUI"
    "$env:LOCALAPPDATA\Unsloth"
    "$env:LOCALAPPDATA\ComfyUI"
    "$env:LOCALAPPDATA\Programs\Ollama"
    "$env:LOCALAPPDATA\Programs\ComfyUI"
    "$env:LOCALAPPDATA\Programs\Unsloth"
    "$env:LOCALAPPDATA\pip\Cache"
    "$env:LOCALAPPDATA\uv\cache"
    "$env:LOCALAPPDATA\torch"
    "$env:APPDATA\ComfyUI"
    "$env:APPDATA\Unsloth"
    "$env:APPDATA\Open WebUI"
    "$env:APPDATA\OpenWebUI"
    "$env:PROGRAMDATA\Ollama"
)

# Check custom storage environment variables
$variables = @(
    "OLLAMA_MODELS"
    "HF_HOME"
    "HF_HUB_CACHE"
    "HUGGINGFACE_HUB_CACHE"
    "HF_DATASETS_CACHE"
    "TRANSFORMERS_CACHE"
    "TORCH_HOME"
    "XDG_CACHE_HOME"
    "DATA_DIR"
    "UV_CACHE_DIR"
    "PIP_CACHE_DIR"
)

Write-Host "`n=== STORAGE ENVIRONMENT VARIABLES ===" -ForegroundColor Cyan

foreach ($name in $variables) {
    foreach ($scope in @("Process", "User", "Machine")) {
        $value = [Environment]::GetEnvironmentVariable($name, $scope)

        if ($value) {
            Write-Host "$name ($scope) = $value"
            $paths += $value
        }
    }
}

# Discover application folders on fixed drives
$drives = Get-CimInstance Win32_LogicalDisk |
    Where-Object DriveType -eq 3

foreach ($drive in $drives) {
    $root = "$($drive.DeviceID)\"

    $paths += Get-ChildItem $root -Directory -Force `
        -ErrorAction SilentlyContinue |
        Where-Object {
            $_.Name -match "ollama|comfy|unsloth|webui|huggingface|^AI$"
        } |
        Select-Object -ExpandProperty FullName
}

# Discover relevant AppData folders
foreach ($root in @($env:LOCALAPPDATA, $env:APPDATA)) {
    $paths += Get-ChildItem $root -Directory -Force `
        -ErrorAction SilentlyContinue |
        Where-Object {
            $_.Name -match "ollama|comfy|unsloth|webui|huggingface"
        } |
        Select-Object -ExpandProperty FullName
}

$paths = $paths |
    Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Container) } |
    ForEach-Object { (Get-Item -LiteralPath $_).FullName } |
    Sort-Object -Unique

Write-Host "`n=== CALCULATING FOLDER SIZES ===" -ForegroundColor Cyan

$results = foreach ($path in $paths) {

    Write-Host "Scanning: $path" -ForegroundColor DarkGray

    $stats = Get-ChildItem -LiteralPath $path `
        -Recurse -File -Force -ErrorAction SilentlyContinue |
        Measure-Object -Property Length -Sum

    [PSCustomObject]@{
        SizeGB = [math]::Round($stats.Sum / 1GB, 2)
        Files  = $stats.Count
        Path   = $path
    }
}

Write-Host "`n=== AI STORAGE REPORT ===" -ForegroundColor Cyan

$results |
    Sort-Object SizeGB -Descending |
    Format-Table -AutoSize -Wrap

Write-Host "`n=== DISK SPACE ===" -ForegroundColor Cyan

$drives | Select-Object DeviceID,
    @{N="TotalGB";E={[math]::Round($_.Size / 1GB, 2)}},
    @{N="UsedGB";E={[math]::Round(($_.Size - $_.FreeSpace) / 1GB, 2)}},
    @{N="FreeGB";E={[math]::Round($_.FreeSpace / 1GB, 2)}} |
    Format-Table -AutoSize