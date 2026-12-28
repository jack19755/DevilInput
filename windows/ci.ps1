# SPDX-License-Identifier: GPL-3.0-or-later
# Use a clean, disposable x64 Windows test runner, never an existing installation.
param([Parameter(Mandatory=$true)][string]$Dist)
$ErrorActionPreference = 'Stop'
$Dist = (Resolve-Path -LiteralPath $Dist).Path
$stem = 'DevilInput-2.0.0-win-dev.1-x64'
if (!(Test-Path -LiteralPath (Join-Path $Dist "$stem-Portable.zip"))) {
    $stem = 'DevilInput-1.7.0-win-dev.1-x64'
}
$hasDiscourse = Test-Path -LiteralPath (Join-Path $Dist "$stem-Portable.zip")
if (!$hasDiscourse) { $stem = 'DevilInput-1.6.0-win-preview.1-x64' }
$target = Join-Path $env:ProgramFiles 'DevilInput'
$setup = Join-Path $Dist "$stem-Setup.exe"
$zip = Join-Path $Dist "$stem-Portable.zip"
$testDir = Join-Path ([IO.Path]::GetTempPath()) ("混世魔王 试打 " + [guid]::NewGuid())
$stage = 'Checking test runner'
function Invoke-TestExe([string]$Path, [string[]]$Flags = @()) {
    $label = (Split-Path -Leaf $Path) + ' ' + ($Flags -join ' ')
    Write-Host "Running $label"
    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName = $Path
    $start.UseShellExecute = $false
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    foreach ($flag in $Flags) { $start.ArgumentList.Add($flag) }
    $p = [Diagnostics.Process]::Start($start)
    $out = $p.StandardOutput.ReadToEndAsync()
    $err = $p.StandardError.ReadToEndAsync()
    if (!$p.WaitForExit(75000)) {
        $p.Kill($true)
        throw "$label timed out"
    }
    $log = ($out.Result + ' ' + $err.Result).Trim()
    if ($log) { Write-Host $log }
    if ($p.ExitCode -ne 0) { throw "$label returned $($p.ExitCode) $log" }
}
try {
    if (!$IsWindows -or ![Environment]::Is64BitProcess) { throw 'Requires PowerShell 7 on Windows x64' }
    $admin = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
    if (!$admin.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Requires an elevated runner' }
    if (Test-Path -LiteralPath $target) { throw 'An installation already exists' }
    $stage = 'Checking release digests'
    $checks = Get-Content -LiteralPath (Join-Path $Dist 'SHA256SUMS')
    foreach ($path in @($setup,$zip)) {
        $digest = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLower()
        if ($checks -cnotcontains "$digest  $(Split-Path -Leaf $path)") { throw "Bad digest for $path" }
    }
    $stage = 'Portable ZIP including non-ASCII paths'
    Expand-Archive -LiteralPath $zip -DestinationPath $testDir
    $bin = Join-Path $testDir "$stem-Portable"
    $com = Join-Path $bin 'DevilInput-ComTest.exe'
    Invoke-TestExe $com @('--removed')
    $check = Join-Path $bin 'DevilInput-Check.exe'
    if ($hasDiscourse) {
        Invoke-TestExe $check @('--require-discourse')
        # Exercise degradation only in the disposable extraction directory.
        $weights = Join-Path $bin 'discourse.nn'
        $saved = Join-Path $testDir 'saved-discourse.nn'
        Move-Item -LiteralPath $weights -Destination $saved
        try {
            Invoke-TestExe $check @('--require-fallback')
            [IO.File]::WriteAllText($weights, 'HSDISC01')
            Invoke-TestExe $check @('--require-fallback')
        } finally {
            [IO.File]::Copy($saved, $weights, $true)
        }
    } else {
        Invoke-TestExe $check
    }
    Invoke-TestExe $com
    Invoke-TestExe (Join-Path $bin 'DevilInput-Preview.exe') @('--smoke')
    Invoke-TestExe (Join-Path $bin 'DevilInput-TsfTest.exe')
    $stage = 'Installer payload and registration'
    Invoke-TestExe $setup @('--verify','--quiet')
    Invoke-TestExe $setup @('--install','--quiet')
    try {
        $stage = 'Installed payload parity'
        $installed = @(Get-ChildItem -LiteralPath $target -File)
        $expected = if ($hasDiscourse) { 13 } else { 12 }
        if ($installed.Count -ne $expected) { throw 'Incomplete installation' }
        foreach ($f in $installed) {
            if ((Get-FileHash -LiteralPath $f.FullName).Hash -ne (Get-FileHash -LiteralPath (Join-Path $bin $f.Name)).Hash) {
                throw "Mismatched file $($f.Name)"
            }
        }
        $stage = 'Registered COM class and TSF profile'
        # The language settings update and TSF registration propagate asynchronously.
        for ($attempt = 1; $attempt -le 6; $attempt++) {
            try {
                Invoke-TestExe $com @('--registered')
                break
            } catch {
                if ($attempt -eq 6 -or $_.Exception.Message -notmatch '0x80004005') { throw }
                Start-Sleep -Seconds 1
            }
        }
        $stage = 'Windows TSF activation'
        Invoke-TestExe $com @('--registered','--activate')
        $stage = 'Repeated registration'
        Invoke-TestExe $setup @('--install','--quiet')
    } finally {
        Invoke-TestExe $setup @('--uninstall','--quiet')
    }
    $stage = 'Cleanup'
    Invoke-TestExe $com @('--removed')
    if (Test-Path -LiteralPath $target) { throw 'Installation folder still exists' }
    Write-Host 'PASS  Windows x64 offline IME preview'
} catch {
    $msg = ("$stage - " + $_.Exception.Message) -replace '[\r\n]+',' '
    Write-Host "::error::$msg"
    throw
} finally {
    if (Test-Path -LiteralPath $testDir) { Remove-Item -LiteralPath $testDir -Recurse -Force }
}
