$paths = @(
    "$env:USERPROFILE\.unsloth",
    "$env:LOCALAPPDATA\Programs\Ollama",
    "$env:LOCALAPPDATA\Programs\Unsloth",
    "D:\OpenWebUI",
    "D:\Ollama"
)

foreach ($path in $paths) {
    if (Test-Path $path) {
        Get-ChildItem $path -Recurse `
            -Filter "llama-server.exe" `
            -ErrorAction SilentlyContinue |
        ForEach-Object {
            Write-Host "`n$($_.FullName)" -ForegroundColor Cyan
            cmd.exe /c "`"$($_.FullName)`" --version 2>&1"
        }
    }
}

Write-Host "`nOllama version:" -ForegroundColor Cyan
ollama --version