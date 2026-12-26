<#
.SYNOPSIS
    Upload firmware files to Raspberry Pi Pico 2 (MicroPython) over serial COM port.
.EXAMPLE
    .\tools\deploy.ps1 -Port COM5
    .\tools\deploy.ps1 -Port COM5 -SkipAutoStart
#>
param(
    [Parameter(Mandatory = $false)]
    [string]$Port = "COM5",
    [switch]$SkipAutoStart
)

$ErrorActionPreference = "Stop"
$fwDir = Join-Path (Split-Path $PSScriptRoot -Parent) "firmware"

Write-Host "Connecting to Pico 2 on $Port..." -ForegroundColor Cyan
$sp = New-Object System.IO.Ports.SerialPort $Port, 115200, "None", 8, "One"
$sp.DtrEnable = $true
$sp.RtsEnable = $true
$sp.ReadTimeout = 2000
$sp.WriteTimeout = 2000
$sp.Open()

try {
    Start-Sleep -Milliseconds 120
    $null = $sp.ReadExisting()
    # Send single Ctrl-C to gracefully stop running demo3d
    $sp.Write([char]3)
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $buf = ""
    while ($sw.ElapsedMilliseconds -lt 2000) {
        Start-Sleep -Milliseconds 50
        $c = $sp.ReadExisting()
        if ($c) { $buf += $c; if ($buf -match ">>>") { break } }
    }

    # Enter Raw REPL
    $sp.Write([char]1)
    Start-Sleep -Milliseconds 200
    $null = $sp.ReadExisting()

    function Exec-Raw($py, $waitMs = 3000) {
        $sp.Write($py + [char]4)
        $t = [Diagnostics.Stopwatch]::StartNew()
        $acc = ""
        while ($t.ElapsedMilliseconds -lt $waitMs) {
            $chunk = $sp.ReadExisting()
            if ($chunk) {
                $acc += $chunk
                if ($acc.Contains([char]4 + ">")) { break }
            } else {
                Start-Sleep -Milliseconds 10
            }
        }
        return $acc
    }

    function Upload-File($localPath, $remotePath) {
        $bytes = [System.IO.File]::ReadAllBytes($localPath)
        $b64 = [Convert]::ToBase64String($bytes)
        $null = Exec-Raw "import binascii; _f = open('$remotePath', 'wb')" 1000
        $chunkSize = 1024
        for ($i = 0; $i -lt $b64.Length; $i += $chunkSize) {
            $len = [Math]::Min($chunkSize, $b64.Length - $i)
            $part = $b64.Substring($i, $len)
            $r = Exec-Raw "_f.write(binascii.a2b_base64('$part'))" 1000
            if ($r -match "Traceback|Error") { throw "Upload failed for ${remotePath}: $r" }
        }
        $res = Exec-Raw "_f.close(); import os; print(os.stat('$remotePath')[6])" 1000
        Write-Host ("  Uploaded {0} ({1} bytes)" -f $remotePath, ($res -replace "[^0-9]", "")) -ForegroundColor Green
    }

    $files = @("hdmi_fb.py", "demo3d.py", "hdmi_test.py")
    if (-not $SkipAutoStart) { $files += "main.py" }

    foreach ($name in $files) {
        Upload-File (Join-Path $fwDir $name) ("/" + $name)
    }

    # Exit Raw REPL and soft-reboot to launch
    $sp.Write([char]2)
    Start-Sleep -Milliseconds 150
    $null = $sp.ReadExisting()
    $sp.Write([char]4)
    Write-Host "Soft rebooting Pico 2..." -ForegroundColor Cyan

    $t2 = [Diagnostics.Stopwatch]::StartNew()
    while ($t2.ElapsedMilliseconds -lt 4500) {
        Start-Sleep -Milliseconds 100
        $c = $sp.ReadExisting()
        if ($c) { Write-Host -NoNewline $c }
    }
    Write-Host "`nDone!" -ForegroundColor Green
} finally {
    if ($sp.IsOpen) { $sp.Close() }
}
