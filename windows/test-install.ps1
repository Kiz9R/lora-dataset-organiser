# Run on a clean Windows account. The desktop shortcut is opt-in for test runners.
param(
    [Parameter(Mandatory)][ValidatePattern('^\d+\.\d+\.\d+$')][string]$Version,
    [switch]$DesktopShortcut
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$name = 'LoRA Dataset Organiser'
$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Kiz9R.LoRADatasetOrganiser_is1'
$menu = Join-Path ([Environment]::GetFolderPath('Programs')) "$name.lnk"
$desktop = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) "$name.lnk"
if ((Test-Path $key) -or (Test-Path -LiteralPath $menu) -or ($DesktopShortcut -and (Test-Path -LiteralPath $desktop))) {
    throw 'Use a clean Windows account to avoid changing an existing installation or shortcut.'
}
$assets = Join-Path $root "dist\windows\$Version"
$setup = Join-Path $assets "LoRA-Dataset-Organiser-Setup-$Version.exe"
$portable = Join-Path $assets "LoRA-Dataset-Organiser-Portable-$Version.exe"
$expected = foreach ($file in $setup, $portable) {
    (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant() + '  ' + (Split-Path $file -Leaf)
}
if (Compare-Object $expected (Get-Content -LiteralPath "$assets\SHA256SUMS.txt")) {
    throw 'Release checksums do not match.'
}
$build = (Get-Item -LiteralPath "$root\build").FullName
$testRoot = (New-Item -Type Directory -Path (Join-Path $build "smoke-$([guid]::NewGuid())")).FullName
$install = Join-Path $testRoot 'Installed app'
$exe = Join-Path $install "$name.exe"
$uninstaller = Join-Path $install 'unins000.exe'
$data = Join-Path $testRoot 'Workspace data'
$db = Join-Path $data 'projects.db'
$silent = '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART'
$tasks = if ($DesktopShortcut) { '/TASKS=desktopicon' } else { '/MERGETASKS=!desktopicon' }

function Invoke-SetupProcess([string]$File, [string]$Options) {
    $process = Start-Process -FilePath $File -ArgumentList "$silent $Options" -WindowStyle Hidden -PassThru -Wait
    if ($process.ExitCode -ne 0) { throw "Setup exited with $($process.ExitCode) for $File" }
}

function Test-BundledStartup([string]$File) {
    # PyInstaller onefile starts a child process which owns the main window.
    $request = Join-Path $data 'close.request'
    $accepted = Join-Path $data 'close.accepted'
    if (Test-Path -LiteralPath $accepted) { Remove-Item -LiteralPath $accepted }
    $savedPath = $env:PATH
    $savedData = $env:LORA_ORGANISER_DATA_DIR
    try {
        $env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
        $env:LORA_ORGANISER_DATA_DIR = $data
        $launcher = Start-Process -FilePath $File -ArgumentList '--installer-smoke-test' -WorkingDirectory $testRoot -WindowStyle Hidden -PassThru
    } finally {
        $env:PATH = $savedPath
        $env:LORA_ORGANISER_DATA_DIR = $savedData
    }
    try {
        $deadline = [datetime]::UtcNow.AddSeconds(60)
        do {
            Start-Sleep -Milliseconds 300
            $gui = Get-Process -Name ([IO.Path]::GetFileNameWithoutExtension($File)) -ErrorAction SilentlyContinue |
                Where-Object { $_.Path -eq $File -and $_.MainWindowTitle -eq $name -and $_.Responding }
            if ($launcher.HasExited) { throw "Early exit for $File" }
        } until ($gui -or [datetime]::UtcNow -gt $deadline)
        if (!$gui -or !(Test-Path -LiteralPath $db)) { throw "No responsive workspace for $File" }
        Write-Host "Responsive window for $File (Qt PID $($gui.Id), launcher PID $($launcher.Id))"
        New-Item -ItemType File -Path $request | Out-Null
        if (!$launcher.WaitForExit(60000)) {
            throw "Timed out exiting $File. Close accepted: $(Test-Path -LiteralPath $accepted). Qt exited: $($gui.HasExited)."
        }
        if ($launcher.ExitCode -ne 0) { throw "$File exited with $($launcher.ExitCode)" }
        if (!(Test-Path -LiteralPath $accepted) -or !$gui.HasExited) { throw "Unconfirmed shutdown for $File" }
    } finally {
        if (!$launcher.HasExited) { $launcher.Kill($true) }
    }
    Write-Host "Verified startup and clean exit of $File"
}

function Assert-Installed {
    if ((Get-ItemProperty $key).DisplayVersion -ne $Version -or
        (Get-FileHash -LiteralPath $exe).Hash -ne (Get-FileHash -LiteralPath $portable).Hash) {
        throw 'Installed payload or version does not match the release.'
    }
    $shell = New-Object -ComObject WScript.Shell
    if ($shell.CreateShortcut($menu).TargetPath -ne $exe -or
        ($DesktopShortcut -and $shell.CreateShortcut($desktop).TargetPath -ne $exe)) {
        throw 'Shortcut verification failed.'
    }
}

function Assert-Uninstalled {
    if ((Test-Path $key) -or (Test-Path -LiteralPath $exe) -or (Test-Path -LiteralPath $menu) -or
        ($DesktopShortcut -and (Test-Path -LiteralPath $desktop)) -or (Get-FileHash -LiteralPath $db).Hash -ne $before) {
        throw 'Uninstall or data preservation verification failed.'
    }
}

try {
    Invoke-SetupProcess $setup "/DIR=""$install"" $tasks"
    Assert-Installed
    Test-BundledStartup $exe
    $before = (Get-FileHash -LiteralPath $db).Hash
} finally {
    if (Test-Path -LiteralPath $uninstaller) { Invoke-SetupProcess $uninstaller '' }
}
Assert-Uninstalled

try {
    # Install a placeholder version using the production AppId and registration.
    $compiler = Join-Path $build 'inno'
    Set-Content -LiteralPath "$testRoot\old.txt" -Value 'Old version fixture'
    & "$compiler\ISCC.exe" /Q '/DAppVersion=0.0.0' "/DPayload=$testRoot\old.txt" "/DBrandIcon=$compiler\SetupClassicIcon.ico" "/O$testRoot" "$PSScriptRoot\installer.iss"
    if ($LASTEXITCODE -ne 0) { throw 'Could not compile the upgrade fixture.' }
    Invoke-SetupProcess "$testRoot\LoRA-Dataset-Organiser-Setup-0.0.0.exe" "/DIR=""$install"" $tasks"
    if ((Get-ItemProperty $key).DisplayVersion -ne '0.0.0') { throw 'Fixture registration failed.' }
    $standalone = Join-Path $testRoot 'Portable app.exe'
    Copy-Item -LiteralPath $portable -Destination $standalone
    Test-BundledStartup $standalone
    $before = (Get-FileHash -LiteralPath $db).Hash
    Invoke-SetupProcess $setup $tasks
    Assert-Installed
    if ((Get-FileHash -LiteralPath $db).Hash -ne $before) { throw 'Upgrade changed the database.' }
    Test-BundledStartup $exe
    $before = (Get-FileHash -LiteralPath $db).Hash
} finally {
    if (Test-Path -LiteralPath $uninstaller) { Invoke-SetupProcess $uninstaller '' }
}
Assert-Uninstalled
if ((Split-Path (Resolve-Path -LiteralPath $testRoot).Path -Parent) -eq $build) {
    Remove-Item -LiteralPath $testRoot -Recurse -Force
}
Write-Host 'Windows installation, upgrade, shortcuts, data preservation and uninstall passed.'
