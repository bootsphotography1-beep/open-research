<#
Registers "Open Research Nightly" for the current user. Preview with -WhatIf.
Window: 21:00-06:00 Pacific = 23:00-08:00 Chicago. night.pyw must gate on
America/Chicago itself, because the logon trigger can fire at any hour.
Undo: Unregister-ScheduledTask -TaskName 'Open Research Nightly'
#>
[CmdletBinding(SupportsShouldProcess)]
param(
    [string]$PythonwPath,
    [ValidateSet(5, 10)][int]$CheckMinutes = 10
)
$ErrorActionPreference = 'Stop'

$taskName = 'Open Research Nightly'
$launcher = Join-Path $env:LOCALAPPDATA 'OpenResearch\night.pyw'

function Resolve-Pythonw {
    param([string]$Path)
    if ($Path) { return (Resolve-Path -LiteralPath $Path).ProviderPath }

    # Skip WindowsApps: those entries can be Microsoft Store stubs.
    $found = Get-Command pythonw.exe -All -CommandType Application -ErrorAction SilentlyContinue |
        Where-Object { $_.Source -notlike '*\WindowsApps\*' } | Select-Object -First 1
    if ($found) { return $found.Source }

    # Standard Python registration, also written by uv. Newest version wins.
    $keys = 'HKCU:\Software\Python\*\*\InstallPath', 'HKLM:\Software\Python\*\*\InstallPath'
    $registered = Get-ItemProperty -Path $keys -ErrorAction SilentlyContinue |
        ForEach-Object { $_.PSObject.Properties['WindowedExecutablePath'] } |
        ForEach-Object { $_.Value } |
        Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Leaf) } |
        Sort-Object { (Get-Item -LiteralPath $_).VersionInfo.FileVersionRaw } -Descending |
        Select-Object -First 1
    if ($registered) { return $registered }
    throw 'pythonw.exe not found. Pass -PythonwPath with its full path.'
}

$pythonw = Resolve-Pythonw $PythonwPath
if ((Split-Path -Leaf $pythonw) -ne 'pythonw.exe' -or -not (Test-Path -LiteralPath $pythonw -PathType Leaf)) {
    throw "Not a pythonw.exe file: $pythonw"
}
if (-not (Test-Path -LiteralPath $launcher -PathType Leaf)) {
    if ($WhatIfPreference) { Write-Warning "Launcher missing: $launcher" }
    else { throw "Launcher missing: $launcher" }
}
if ((Get-TimeZone).Id -ne 'Pacific Standard Time') {
    Write-Warning 'Windows is not on Pacific time; 21:00 local will not be 23:00 Chicago.'
}

$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute $pythonw -Argument "`"$launcher`"" `
    -WorkingDirectory (Split-Path -Parent $launcher)

# Wake applies to the whole task, so repeats are confined to the night window.
# Starting yesterday lets an install during the window join it.
$start = (Get-Date).Date.AddDays(-1).AddHours(21)
$nightly = New-ScheduledTaskTrigger -Daily -At $start
$nightly.Repetition = (New-ScheduledTaskTrigger -Once -At $start `
    -RepetitionInterval (New-TimeSpan -Minutes $CheckMinutes) `
    -RepetitionDuration (New-TimeSpan -Hours 11)).Repetition
# No UTC offset: keeps 21:00 local across daylight-saving changes.
$nightly.StartBoundary = $start.ToString('s', [Globalization.CultureInfo]::InvariantCulture)
$logon = New-ScheduledTaskTrigger -AtLogOn -User $user

$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
# Leave time for a fall-back DST night and delayed review delivery.
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -WakeToRun `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -Hidden `
    -ExecutionTimeLimit (New-TimeSpan -Hours 11)

$task = New-ScheduledTask -Action $action -Trigger $nightly, $logon -Principal $principal `
    -Settings $settings -Description 'Runs Open Research nightly, 23:00-08:00 Chicago time.'

if ($PSCmdlet.ShouldProcess("$taskName ($pythonw)", 'Register scheduled task (replaces any existing one)')) {
    Register-ScheduledTask -TaskName $taskName -InputObject $task -Force
}
