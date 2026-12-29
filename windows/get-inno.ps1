# Install only the portable compiler into the ignored build directory.
$ErrorActionPreference = 'Stop'
$version = '7.1.1'
$sha256 = '8a5a6711c3766a6e5fb74f280ba0e3551e719ce94538d901fdbd1f8f9920b3f0'
$url = "https://github.com/jrsoftware/issrc/releases/download/is-$($version.Replace('.', '_'))/innosetup-$version-x64.exe"
$build = New-Item -ItemType Directory -Force -Path (Join-Path $PSScriptRoot '..\build')
$directory = Join-Path $build.FullName 'inno'
$installer = Join-Path $build.FullName "innosetup-$version-x64.exe"
Invoke-WebRequest -Uri $url -OutFile $installer -UseBasicParsing
if ((Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash -ne $sha256) {
    throw 'Inno Setup download failed SHA-256 verification.'
}
$options = "/PORTABLE=1 /CURRENTUSER /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR=""$directory"""
$process = Start-Process -FilePath $installer -ArgumentList $options -WindowStyle Hidden -PassThru -Wait
if ($process.ExitCode -ne 0 -or !(Test-Path -LiteralPath "$directory\ISCC.exe")) {
    throw "Portable Inno Setup installation failed ($($process.ExitCode))."
}
Write-Host "Compiler ready in $directory"
