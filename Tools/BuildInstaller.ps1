# Build only. This never publishes a GitHub release or installs Connect.
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][ValidatePattern('\A(0|[1-9][0-9]{0,4})(\.(0|[1-9][0-9]{0,4})){2}\z')][string] $Version,
    [string] $SigningThumbprint
)
$ErrorActionPreference = 'Stop'
if ($Version -eq '0.0.0' -or ($Version.Split('.') | Where-Object { [int]$_ -gt 65534 })) {
    throw 'Use a nonzero stable version with three components from 0 to 65534.'
}
$root = Split-Path -Parent $PSScriptRoot
$dest = Join-Path $root "Releases\$Version"
$work = Join-Path $root ".check\setup-$Version"
$toolDir = Join-Path $root '.check\installer-tools'
$vpk = Join-Path $toolDir 'vpk.exe'
$zip = Join-Path $root 'Mimic-Connect-win-x64.zip'
$python = Join-Path $root 'NativeTracker\runtime\env\Scripts\python.exe'
$nuget = 'https://api.nuget.org/v3/index.json'
if (Test-Path -LiteralPath $dest) { throw "Release $Version already exists. Use a new version." }
if (!(Test-Path -LiteralPath $zip)) { throw 'Build the portable ZIP with Tools\BuildConnect.ps1 first.' }
if ($SigningThumbprint -and $SigningThumbprint -notmatch '\A[A-Fa-f0-9]{40}\z') { throw 'Expected a certificate thumbprint.' }
$check = Join-Path $PSScriptRoot 'CheckConnectRelease.py'
& $python -I -S -B $check --portable $zip --version $Version
if ($LASTEXITCODE) { throw "Rebuild the portable ZIP with Tools\BuildConnect.ps1 -Version $Version -Replace." }
$zipHash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash
$env:NUGET_PACKAGES = Join-Path $root '.check\installer-packages'
$env:DOTNET_CLI_HOME = Join-Path $root '.check\installer-dotnet'
$env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
if (!(Test-Path -LiteralPath $vpk)) {
    dotnet tool install vpk --version 1.2.161 --tool-path $toolDir --source $nuget
    if ($LASTEXITCODE) { throw 'Velopack installation failed.' }
}
$work = Join-Path $work ([guid]::NewGuid().ToString('N'))
$stage = Join-Path $work 'app'
$feed = Join-Path $work 'feed'
$release = Join-Path $work "release\$Version"
New-Item -ItemType Directory -Path $stage,$feed,$release -Force | Out-Null
& $python -I -S -B "$PSScriptRoot\ExportConnectSource.py" --output "$release\Mimic-Connect-Source.zip"
if ($LASTEXITCODE) { throw 'Source export failed.' }
& $python -I -B "$PSScriptRoot\stage_installer.py" $zip $stage
if ($LASTEXITCODE) { throw 'Unable to stage the portable tracker.' }
Copy-Item -LiteralPath "$root\Connect\Velopack-LICENSE.txt" -Destination "$stage\Notices\Velopack-LICENSE.txt"
$license = Join-Path $root 'Connect\LICENSE'
if (!(Test-Path -LiteralPath $license)) { $license = Join-Path $root 'LICENSE' }
Copy-Item -LiteralPath $license -Destination "$stage\Notices\Mimic-Connect-LICENSE.txt"
$icon = Join-Path $work 'Mimic.ico'
dotnet publish "$root\Connect\MimicConnect.csproj" -c Release -r win-x64 --self-contained true --nologo --source $nuget --disable-build-servers --artifacts-path "$work\artifacts" -p:MimicInstaller=true "-p:MimicIcon=$icon" "-p:Version=$Version" -p:DebugType=None -p:DebugSymbols=false -o $stage
if ($LASTEXITCODE) { throw 'Connect publish failed.' }
$sign = @()
if ($SigningThumbprint) {
    $sign = @('--signParams',"/sha1 $SigningThumbprint /fd SHA256 /tr http://timestamp.digicert.com /td SHA256")
}
& $vpk pack -u MimicConnect -v $Version -r win-x64 -p $stage -o $feed --packTitle 'Mimic Connect' --packAuthors Koiarch --mainExe MimicConnect.exe --noPortable --icon $icon --shortcuts 'Desktop,StartMenuRoot' --splashProgressColor '#7EF2CF' @sign
if ($LASTEXITCODE) { throw 'Installer creation failed.' }
$setup = @(Get-ChildItem -LiteralPath $feed -File -Filter '*Setup.exe')
if ($setup.Count -ne 1) { throw 'Expected exactly one installer.' }
Rename-Item -LiteralPath $setup[0].FullName -NewName 'Mimic-Connect-Setup.exe'
# Never derive a disk path from feed JSON. Only promote the five reviewed files
# and their checksum list after validating them together in the isolated build.
$outputs = @('Mimic-Connect-Setup.exe','releases.win.json',"MimicConnect-$Version-full.nupkg")
foreach ($name in $outputs) { Copy-Item -LiteralPath (Join-Path $feed $name) -Destination $release }
Copy-Item -LiteralPath $zip -Destination $release
if ((Get-FileHash -LiteralPath "$release\Mimic-Connect-win-x64.zip" -Algorithm SHA256).Hash -ne $zipHash) {
    throw 'The portable archive changed during the build. Retry from a stable checkout.'
}
& $python -I -S -B $check $release --write-checksums --match-source
if ($LASTEXITCODE) { throw 'Release validation failed.' }
[IO.Directory]::CreateDirectory((Split-Path -Parent $dest)) | Out-Null
[IO.Directory]::Move($release, $dest)
Write-Output "Local release ready in $dest"
Write-Output "Isolated validation directory: $work"
