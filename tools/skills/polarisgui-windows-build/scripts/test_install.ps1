# Default: verify only the selected file. -Install runs a fresh, offline smoke test.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Setup,
    [Parameter(Mandatory)][ValidatePattern('^[A-Fa-f0-9]{64}$')][string]$ExpectedHash,
    [switch]$Install,
    [string]$Report
)
$ErrorActionPreference = 'Stop'
$exe = (Resolve-Path -LiteralPath $Setup).Path
$hash = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash
if ($hash -ne $ExpectedHash) { throw 'Setup SHA-256 mismatch' }
if (!$Install) { Write-Output "SHA-256 verified only: $hash"; return }
if ($env:OS -ne 'Windows_NT' -or ![Environment]::Is64BitProcess) {
    throw 'Use a Windows x64 PowerShell session'
}
if (!$Report -or (Test-Path -LiteralPath $Report)) { throw 'Choose a new JSON report path' }
$folder = Split-Path -Parent ([IO.Path]::GetFullPath($Report))
if (!(Test-Path -LiteralPath $folder -PathType Container)) { throw 'Report directory missing' }
$appDir = Join-Path $env:LOCALAPPDATA 'PolarisGUI'
if ((Test-Path -LiteralPath $appDir) -or (Get-Process -Name polarisgui -ErrorAction SilentlyContinue)) {
    throw 'Existing PolarisGUI installation or process. Use a clean test profile.'
}
function Get-WebViewVersion {
    foreach ($root in 'HKLM:\SOFTWARE\WOW6432Node','HKCU:\SOFTWARE') {
        $key = "$root\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
        $v = (Get-ItemProperty -LiteralPath $key -Name pv -ErrorAction SilentlyContinue).pv
        if ($v -and $v -ne '0.0.0.0') { return $v }
    }
    return ''
}
$network = [Net.NetworkInformation.NetworkInterface]::GetIsNetworkAvailable()
if ($network) { throw 'An active network was detected. Use an offline test environment.' }
$oldPath = $env:Path
try {
    $env:Path = "$env:WINDIR\System32;$env:WINDIR;$env:WINDIR\System32\WindowsPowerShell\v1.0"
    $before = Get-WebViewVersion
    $installer = Start-Process -FilePath $exe -ArgumentList '/S' -PassThru
    $null = $installer.Handle
    if (!$installer.WaitForExit(360000)) { throw 'Setup timed out. Inspect the process before retrying.' }
    if ($installer.ExitCode -ne 0) { throw "Installation failed with exit code $($installer.ExitCode)" }
    $after = Get-WebViewVersion
    if (!$after) { throw 'WebView2 Runtime not detected' }
    $program = Join-Path $appDir 'polarisgui.exe'
    $adb = & "$appDir\runtime\adb\adb.exe" version
    if ($LASTEXITCODE -ne 0) { throw 'Bundled adb version failed' }
    $python = & "$appDir\runtime\python\python.exe" -I -B -X utf8 -c "import sys, ssl, sqlite3, worker, remote_worker, winscope_proxy, alarm_filter, vhr_platform; print(sys.version); print(worker.__file__); print(winscope_proxy.__file__); print(sqlite3.sqlite_version)"
    if ($LASTEXITCODE -ne 0) { throw 'Bundled Python imports failed' }
    $app = Start-Process -FilePath $program -WorkingDirectory $env:TEMP -PassThru
    $null = $app.Handle
    $deadline = (Get-Date).AddSeconds(60)
    do {
        Start-Sleep -Seconds 2
        $app.Refresh()
        if ($app.HasExited) { throw "App exited with code $($app.ExitCode)" }
        $children = @(Get-CimInstance Win32_Process -Filter "Name='msedgewebview2.exe' AND ParentProcessId=$($app.Id)")
        if ($app.MainWindowHandle.ToInt64() -and $app.Responding -and $children.Count) { break }
    } while ((Get-Date) -lt $deadline)
    $result = [ordered]@{
        SetupHash=$hash; Executable=$program; InstallExit=$installer.ExitCode
        NetworkStart=$network; NetworkEnd=[Net.NetworkInformation.NetworkInterface]::GetIsNetworkAvailable()
        WebViewBefore=$before; WebViewAfter=$after; Adb=@($adb); Python=@($python)
        Process=$app.Id; Title=$app.MainWindowTitle; Window=$app.MainWindowHandle.ToInt64()
        Responding=$app.Responding; WebViewProcesses=$children.Count; TestTime=(Get-Date).ToString('o')
    }
    $result | ConvertTo-Json | Out-File -LiteralPath $Report -Encoding UTF8 -NoClobber
    if ($result.NetworkEnd -or !$result.Window -or !$result.Responding -or !$children.Count) {
        throw "Smoke test incomplete. Inspect $Report"
    }
    Write-Output "Window ready. Inspect the rendered UI. Report: $Report"
} finally {
    $env:Path = $oldPath
}
