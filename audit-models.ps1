$paths = @(
    "$HOME\.cache\huggingface\hub"
    "$HOME\.unsloth\studio\cache\huggingface\hub"
    "$HOME\.unsloth\studio\models"
    $env:HF_HUB_CACHE
    $env:HUGGINGFACE_HUB_CACHE
)

if ($env:HF_HOME) {
    $paths += "$env:HF_HOME\hub"
}

$paths | Where-Object {
    $_ -and (Test-Path $_)
} | Sort-Object -Unique | ForEach-Object {

    Write-Host "`nStorage: $_" -ForegroundColor Cyan

    Get-ChildItem $_ -Directory -Force | ForEach-Object {
        $size = (
            Get-ChildItem $_.FullName -Recurse -File -Force |
            Where-Object {
                -not ($_.Attributes -band
                    [IO.FileAttributes]::ReparsePoint)
            } |
            Measure-Object Length -Sum
        ).Sum

        [PSCustomObject]@{
            SizeGB = [math]::Round($size / 1GB, 2)
            Model  = $_.Name
        }
    } | Sort-Object SizeGB -Descending |
        Format-Table -AutoSize
}