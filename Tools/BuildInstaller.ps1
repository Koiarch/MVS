# Build only. This never publishes a GitHub release or installs Connect.
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][ValidatePattern('^\d+\.\d+\.\d+$')][string] $Version,
    [string] $SigningThumbprint
)
$ErrorActionPreference = 'Stop'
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
if ($SigningThumbprint -and $SigningThumbprint -notmatch '^[A-Fa-f0-9]{40}$') { throw 'Expected a certificate thumbprint.' }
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
New-Item -ItemType Directory -Path $stage,$feed -Force | Out-Null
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
$manifest = Get-Content -Raw -LiteralPath "$feed\releases.win.json" | ConvertFrom-Json
$full = @($manifest.Assets | Where-Object { $_.Type -eq 'Full' -and $_.Version -eq $Version })
if ($full.Count -ne 1 -or $full[0].PackageId -ne 'MimicConnect') { throw 'Unexpected release identity.' }
$pkg = Join-Path $feed $full[0].FileName
if ((Get-FileHash -LiteralPath $pkg).Hash -ne $full[0].SHA256) { throw 'Package checksum mismatch.' }
$outputs = @('Mimic-Connect-Setup.exe','releases.win.json',$full[0].FileName)
$lines = foreach ($name in $outputs) { "$((Get-FileHash -LiteralPath (Join-Path $feed $name)).Hash.ToLowerInvariant())  $name" }
$lines | Set-Content -LiteralPath "$feed\SHA256SUMS.txt" -Encoding ascii
New-Item -ItemType Directory -Path $dest | Out-Null
foreach ($name in ($outputs + 'SHA256SUMS.txt')) { Copy-Item -LiteralPath (Join-Path $feed $name) -Destination $dest }
Write-Output "Local release ready in $dest"
Write-Output "Isolated validation directory: $work"
