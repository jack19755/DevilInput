# SPDX-License-Identifier: GPL-3.0-or-later
# Use a clean, disposable x64 Windows test runner, never an existing installation.
param(
    [Parameter(Mandatory=$true)][string]$Dist,
    [string]$PreviousSetup
)
$ErrorActionPreference = 'Stop'
$Dist = (Resolve-Path -LiteralPath $Dist).Path
$stem = 'DevilInput-2.2.0-x64'
if (!(Test-Path -LiteralPath (Join-Path $Dist "$stem-Portable.zip"))) {
    $stem = 'DevilInput-2.1.0-x64'
}
$minor = if ($stem -like 'DevilInput-2.2.*') { 2 } else { 1 }
$current = Test-Path -LiteralPath (Join-Path $Dist "$stem-Portable.zip")
if (!$current) {
    if ($PreviousSetup) { throw 'Upgrade verification requires Windows 2.1.0 or newer' }
    $stem = 'DevilInput-2.0.0-win-dev.1-x64'
    if (!(Test-Path -LiteralPath (Join-Path $Dist "$stem-Portable.zip"))) {
        $stem = 'DevilInput-1.7.0-win-dev.1-x64'
    }
}
$hasDiscourse = Test-Path -LiteralPath (Join-Path $Dist "$stem-Portable.zip")
if (!$hasDiscourse) { $stem = 'DevilInput-1.6.0-win-preview.1-x64' }
$target = Join-Path $env:ProgramFiles 'DevilInput'
$setup = Join-Path $Dist "$stem-Setup.exe"
$zip = Join-Path $Dist "$stem-Portable.zip"
$testDir = Join-Path ([IO.Path]::GetTempPath()) ("混世魔王 试打 " + [guid]::NewGuid())
$stage = 'Checking test runner'
function Invoke-TestExe([string]$Path, [string[]]$Flags = @(), [int]$ExpectedCode = 0) {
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
    if ($p.ExitCode -ne $ExpectedCode) { throw "$label returned $($p.ExitCode), expected $ExpectedCode $log" }
}
function Test-SharedData([string]$Folder) {
    # Ubuntu 2.2.0 uses the same 22 inputs as 2.1.0 and adds desktop.bin.
    $seen = @{}
    foreach ($line in Get-Content -LiteralPath (Join-Path $PSScriptRoot 'models.sha256')) {
        if ($line -cnotmatch '^([0-9a-f]{64})  ([a-zA-Z0-9_-]+[.](?:nn|json|txt|sqlite|bin))$') {
            throw 'Invalid entry in models.sha256'
        }
        $name = $Matches[2]
        if ($seen.ContainsKey($name)) { throw "Duplicate model $name" }
        $seen[$name] = $Matches[1]
        $actual = (Get-FileHash -LiteralPath (Join-Path $Folder $name) -Algorithm SHA256).Hash
        if ($actual -ne $seen[$name]) { throw "Ubuntu model mismatch for $name" }
    }
    if ($seen.Count -ne 22) { throw 'Incomplete model manifest' }
    $index = (Get-FileHash -LiteralPath (Join-Path $Folder 'desktop.bin') -Algorithm SHA256).Hash
    if ($index -ne '81a16fb40077acbd3da73ef131c12194952b725e6ecf292bb55169ad9f78cd7d') {
        throw 'Native statistics index differs from Ubuntu 2.2.0'
    }
    Write-Host 'PASS  All 22 shared resources and desktop.bin match Ubuntu 2.2.0'
}
function Get-FileSnapshot([string]$Folder) {
    foreach ($file in Get-ChildItem -LiteralPath $Folder -Force -File | Sort-Object Name) {
        "$($file.Name) $((Get-FileHash -LiteralPath $file.FullName).Hash)"
    }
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
    if ($current) {
        $stage = 'Windows package identity and shared Ubuntu model digests'
        foreach ($path in @($setup, (Join-Path $bin 'DevilInput.dll'), (Join-Path $bin 'DevilInput-Preview.exe'))) {
            $v = [Diagnostics.FileVersionInfo]::GetVersionInfo($path)
            if ($v.FileMajorPart -ne 2 -or $v.FileMinorPart -ne $minor -or $v.FileBuildPart -ne 0) {
                throw "Wrong version for $path"
            }
        }
        if (@(Get-ChildItem -LiteralPath $bin -Force -File).Count -ne 31) { throw 'Unexpected ZIP contents' }
        Test-SharedData $bin
    }
    $com = Join-Path $bin 'DevilInput-ComTest.exe'
    Invoke-TestExe $com @('--removed')
    $check = Join-Path $bin 'DevilInput-Check.exe'
    if ($hasDiscourse) {
        $stage = 'Portable keyboard and discourse tests'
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
    $stage = 'Direct COM, preview GUI and TSF edit-session tests'
    Invoke-TestExe $com
    Invoke-TestExe (Join-Path $bin 'DevilInput-Preview.exe') @('--smoke')
    Invoke-TestExe (Join-Path $bin 'DevilInput-TsfTest.exe')
    $stage = 'Installer payload and registration'
    Invoke-TestExe $setup @('--verify','--quiet')
    if ($PreviousSetup) {
        # Never install arbitrary prior payloads on the privileged runner.
        $stage = 'Validate the previous installer'
        $previous = (Resolve-Path -LiteralPath $PreviousSetup).Path
        switch ((Get-FileHash -LiteralPath $previous -Algorithm SHA256).Hash) {
            'cc0a66558df2bcd6082e9e292a82e4854b2b57328acb185014074f5af6675eca' {
                if ($minor -ne 2) { throw 'Expected 2.2.0 as the upgrade target' }
                $oldVersion = '2.1.0'
                $oldCount = 28
            }
            '4e774c61febb235b15c62981c1d582b55757206e80399b9f05ae77d7a61877af' {
                $oldVersion = '1.6.0-win-preview.1'
                $oldCount = 12
            }
            default { throw 'Unexpected previous installer' }
        }
        $stage = "Upgrade from $oldVersion using the original uninstaller"
        Invoke-TestExe $previous @('--install','--quiet')
        try {
            $before = @(Get-FileSnapshot $target)
            if ($before.Count -ne $oldCount) { throw 'Incomplete previous installation' }
            if ($oldVersion -eq '2.1.0') {
                $old = [Diagnostics.FileVersionInfo]::GetVersionInfo((Join-Path $target 'DevilInput.dll'))
                if ($old.FileMajorPart -ne 2 -or $old.FileMinorPart -ne 1 -or $old.FileBuildPart -ne 0) {
                    throw 'Unexpected previous DLL version'
                }
                Test-SharedData $target
            }
            # Refuse to overwrite another version, even with --quiet.
            Invoke-TestExe $setup @('--install','--quiet') -ExpectedCode 1
            $after = @(Get-FileSnapshot $target)
            if (Compare-Object -ReferenceObject $before -DifferenceObject $after -CaseSensitive) {
                throw 'Refused upgrade modified the old installation'
            }
        } finally {
            Invoke-TestExe $previous @('--uninstall','--quiet')
        }
        Invoke-TestExe $com @('--removed')
        if (Test-Path -LiteralPath $target) { throw 'Previous version was not removed' }
        Write-Host "PASS  Protected all $oldCount files and removed $oldVersion with its own installer"
    }
    $stage = 'Installation and registration'
    Invoke-TestExe $setup @('--install','--quiet')
    try {
        $stage = 'Installed payload parity'
        $installed = @(Get-ChildItem -LiteralPath $target -File -Force)
        $expected = if ($current) { 28 } elseif ($hasDiscourse) { 13 } else { 12 }
        if ($installed.Count -ne $expected) { throw 'Incomplete installation' }
        if ($current) { Test-SharedData $target }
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
    Write-Host "PASS  Windows x64 offline IME $stem"
} catch {
    $msg = ("$stage - " + $_.Exception.Message) -replace '[\r\n]+',' '
    Write-Host "::error::$msg"
    throw
} finally {
    if (Test-Path -LiteralPath $testDir) { Remove-Item -LiteralPath $testDir -Recurse -Force }
}
