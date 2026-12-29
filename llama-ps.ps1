while ($true) {
    Clear-Host

    Get-Process -Name "llama-server" -ErrorAction SilentlyContinue |
        Select-Object Id, ProcessName, CPU, Threads,
            @{N="WorkingSet_GB";E={
                [math]::Round($_.WorkingSet64 / 1GB, 2)
            }},
            @{N="PrivateMemory_GB";E={
                [math]::Round($_.PrivateMemorySize64 / 1GB, 2)
            }} |
        Format-Table -AutoSize

    Start-Sleep -Seconds 2
}