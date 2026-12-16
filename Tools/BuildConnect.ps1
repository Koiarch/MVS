# Local, offline release build. No camera, microphone or Connect UI is opened.
[CmdletBinding()]
param(
    [switch] $Replace,
    [ValidatePattern('\A(0|[1-9][0-9]{0,4})(\.(0|[1-9][0-9]{0,4})){2}\z')][string] $Version = '1.1.0'
)
$ErrorActionPreference = 'Stop'
if ($Version -eq '0.0.0' -or ($Version.Split('.') | Where-Object { [int]$_ -gt 65534 })) {
    throw 'Use a nonzero stable version with three components from 0 to 65534.'
}
$root = Split-Path -Parent $PSScriptRoot
$project = Join-Path $root 'Connect\MimicConnect.csproj'
$archive = Join-Path $root 'Mimic-Connect-win-x64.zip'
$runtime = Join-Path $root 'NativeTracker\runtime'
$homeLine = Get-Content -LiteralPath "$runtime\env\pyvenv.cfg" | Where-Object { $_ -match '^home\s*=' }
$baseName = Split-Path -Leaf ($homeLine -replace '^home\s*=\s*', '')
$python = Join-Path $runtime "$baseName\python.exe"
if (!(Test-Path -LiteralPath $project) -or !(Test-Path -LiteralPath $python)) {
    throw 'The Connect project and prepared NativeTracker environment are required.'
}
if ((Test-Path -LiteralPath $archive) -and !$Replace) {
    throw 'The release ZIP already exists. Use -Replace to update it after a successful build.'
}
$dotnet = (Get-Command dotnet.exe).Source
$dotroot = Split-Path -Parent $dotnet
$tempName = 'connect-' + [guid]::NewGuid().ToString('N')
$work = Join-Path $root ".check\$tempName"
$publish = Join-Path $work 'publish'
New-Item -ItemType Directory -Path $work -Force | Out-Null
try {
    & "$runtime\env\Scripts\python.exe" -I -B "$PSScriptRoot\sample_frames.py" "$work\Preview"
    if ($LASTEXITCODE) { throw 'Unable to generate the test avatar.' }
    # ResolveRuntimePackAssets normally downloads separate runtime packs. Use
    # installed shared frameworks matching the SDK's exact version instead.
    @'
<Project>
  <Target Name="LocateOfflineRuntime" BeforeTargets="ResolveRuntimePackAssets">
    <ItemGroup>
      <ResolvedRuntimePack Update="@(ResolvedRuntimePack)">
        <PackageDirectory>$(MSBuildThisFileDirectory)%(ResolvedRuntimePack.FrameworkName)\%(ResolvedRuntimePack.NuGetPackageVersion)</PackageDirectory>
      </ResolvedRuntimePack>
    </ItemGroup>
  </Target>
</Project>
'@ | Set-Content -LiteralPath "$work\offline.targets" -Encoding UTF8
    @'
import json, sys, shutil
from pathlib import Path
from xml.etree import ElementTree as ET
sdk, staging = map(Path, sys.argv[1:])
for framework in ('Microsoft.NETCore.App', 'Microsoft.AspNetCore.App', 'Microsoft.WindowsDesktop.App'):
    for source in (sdk / 'shared' / framework).glob('11.0.*'):
        version = source.name
        pack = staging / framework / version
        manifest = json.loads((source / (framework + '.deps.json')).read_text('utf-8-sig'))
        assets = next(iter(manifest['targets'][manifest['runtimeTarget']['name']].values()))
        tree = ET.Element('FileList', FrameworkName=framework, TargetFrameworkIdentifier='.NETCoreApp', TargetFrameworkVersion='11.0')
        if framework == 'Microsoft.NETCore.App':
            assets['native']['hostfxr.dll'] = {}
        for kind, label in [('runtime', 'Managed'), ('native', 'Native'), ('resources', 'Resources')]:
            for filename, meta in assets.get(kind, {}).items():
                original = sdk / 'host' / 'fxr' / version / filename if filename == 'hostfxr.dll' else source / filename
                dest = pack / filename
                dest.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(original, dest)
                entry = ET.SubElement(tree, 'File', Type=label, Path=filename)
                if framework == 'Microsoft.WindowsDesktop.App':
                    entry.set('Profile', 'WindowsForms;WPF')
                for field, attribute in [('fileVersion','FileVersion'), ('assemblyVersion','AssemblyVersion'), ('locale','Culture')]:
                    if field in meta:
                        entry.set(attribute, meta[field])
        (pack / 'data').mkdir(exist_ok=True)
        ET.ElementTree(tree).write(pack / 'data' / 'RuntimeList.xml', encoding='utf-8')
'@ | & $python -I -S -B - $dotroot $work
    if ($LASTEXITCODE) { throw 'Unable to stage the installed .NET 11 Windows runtime.' }
    & $dotnet publish $project --configuration Release --runtime win-x64 --self-contained true --nologo `
        --artifacts-path "$work\artifacts" --output $publish -p:EnableRuntimePackDownload=false `
        -p:CustomAfterMicrosoftCommonTargets="$work\offline.targets" -p:RestoreSources="$work" `
        "-p:Version=$Version" -p:NuGetAudit=false -p:DebugType=None -p:DebugSymbols=false -p:PublishReadyToRun=false
    if ($LASTEXITCODE) { throw 'Offline publish failed. Check the .NET 11 Windows SDK, desktop and ASP.NET runtimes.' }

    @'
import csv, hashlib, json, re, shutil, subprocess, sys, threading, zipfile
from pathlib import Path, PurePosixPath

root, work, sdk = map(Path, sys.argv[1:])
publish = work / 'publish'
source = root / 'NativeTracker'
base = Path(sys.base_prefix)
site = source / 'runtime/env/Lib/site-packages'
portable = 'NativeTracker/python/'
for name in ('MimicConnect.exe', 'MimicConnect.dll', 'hostfxr.dll', 'hostpolicy.dll',
             'coreclr.dll', 'System.Private.CoreLib.dll', 'System.Windows.Forms.dll', 'Microsoft.AspNetCore.dll'):
    if not (publish / name).is_file():
        raise RuntimeError('Missing published ' + name)
options = json.loads((publish / 'MimicConnect.runtimeconfig.json').read_text())['runtimeOptions']
if not options.get('includedFrameworks') or options.get('frameworks'):
    raise RuntimeError('Publish did not produce a self-contained host')
if sys.version_info[:2] != (3, 12) or sys.maxsize < 2**32:
    raise RuntimeError('A 64-bit CPython 3.12 base installation is required')
notices = publish / 'Notices'
notices.mkdir()
license_file = root / 'Connect/LICENSE'
shutil.copyfile(license_file if license_file.exists() else root / 'LICENSE', notices / 'Mimic-Connect-LICENSE.txt')
for name in ('LICENSE.txt', 'ThirdPartyNotices.txt'):
    shutil.copyfile(sdk / name, notices / ('dotnet-' + name))
(notices / 'Components.txt').write_text("""Mimic Connect for Windows x64
.NET, ASP.NET Core and Windows Desktop runtime licenses are included here.
CPython and its bundled libraries: see NativeTracker/python/LICENSE.txt.
Python dependencies: see the individual *.dist-info license and metadata files
under NativeTracker/python/Lib/site-packages. FlatBuffers (Google) is Apache
2.0. A copy of that license is in the mediapipe distribution's licenses folder.
MediaPipe face, hand and lite pose landmarker model bundles are by Google.
The original sources and SHA-256 hashes of the included models are below.
""", encoding='utf-8')
(publish / 'START HERE.txt').write_text("""MIMIC CONNECT   /   Windows x64

1. Extract the entire ZIP to a writable folder. Keep every file together.
2. Run MimicConnect.exe and leave the window open while using Mimic.
3. In Mimic choose Test avatar to check tracking without using your camera.
4. To use a real camera, choose Start webcam in Mimic. Check that the
   six digits in Mimic and Connect match before clicking Allow.
   Deny any unexpected request. Camera consent is never saved.
5. Minimize Connect to the system tray. Left-click its icon to reopen it.
   Camera approval prompts bring the window back automatically.
6. Stop in either app or right-click the tray icon and choose Stop or Quit.

Python and .NET are included. No camera is needed for Test avatar.
If the app cannot load, check that the ZIP was fully extracted.
Component licenses and model sources are listed in the Notices folder.
""", encoding='utf-8')

private = str(Path.home()).lower().encode()
def add(path, name):
    if path.is_symlink() or path.is_junction():
        raise RuntimeError('Unexpected link: ' + name)
    if path.suffix.lower() in ('.pyc', '.pyo', '.pdb', '.pth') or {'.github', '__pycache__'} & set(path.parts):
        return
    if path.name in ('direct_url.json', 'REQUESTED', 'INSTALLER', 'RECORD'):
        return
    if not path.is_file():
        raise RuntimeError('Missing dependency: ' + name)
    if path.suffix.lower() in ('.txt','.json','.cfg','.py','.ini','.xml','.toml') and private in path.read_bytes().lower():
        raise RuntimeError('Local user path in ' + name)
    bundle.write(path, name)

archive = work / 'Mimic-Connect-win-x64.zip'
with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED, compresslevel=2) as bundle:
    for name in ('Studio.png','Speech.png'):
        add(work / 'Preview' / name, 'Preview/' + name)
    for name in ('worker.py','motion.py','requirements.txt'):
        add(source / name, 'NativeTracker/' + name)
    pins = dict(re.findall(r"'([a-z_]+)': '([0-9a-f]{64})'", (source / 'setup.py').read_text()))
    for name in ('face_landmarker','pose_landmarker_lite','hand_landmarker'):
        model = source / 'models' / (name + '.task')
        digest = hashlib.sha256(model.read_bytes()).hexdigest()
        if pins.get(name) != digest:
            raise RuntimeError('Unverified tracking model: ' + name)
        with (notices / 'Components.txt').open('a', encoding='utf-8') as f:
            f.write(f"\nhttps://storage.googleapis.com/mediapipe-models/{name.removesuffix('_lite')}/{name}/float16/1/{name}.task\n{digest}\n")
        add(model, 'NativeTracker/models/' + model.name)
    for path in sorted(publish.rglob('*')):
        if path.is_file():
            add(path, path.relative_to(publish).as_posix())
    for name in ('python.exe','python3.dll','python312.dll','vcruntime140.dll','vcruntime140_1.dll','LICENSE.txt'):
        add(base / name, portable + name)
    # No virtualenv launchers, local Python configuration, pip caches or user site.
    for folder in ('Lib', 'DLLs'):
        for path in sorted((base / folder).rglob('*')):
            rel = path.relative_to(base)
            if set(rel.parts) & {'site-packages','ensurepip','test','venv','idlelib','tkinter','turtledemo','__pycache__'}:
                continue
            if path.is_file():
                add(path, portable + rel.as_posix())
    # Wheel inventories keep local scripts, downloads and unrelated user files out.
    paths = set()
    for record in site.glob('*.dist-info/RECORD'):
        with record.open(encoding='utf-8', newline='') as f:
            for row in csv.reader(f):
                rel = PurePosixPath(row[0].replace('\\','/'))
                if '..' not in rel.parts and not rel.is_absolute() and ':' not in str(rel):
                    paths.add(str(rel))
    for name in sorted(paths):
        # Capture uses DirectShow. Exclude the optional video file codec plugin.
        if re.fullmatch(r'cv2/opencv_videoio_ffmpeg[^/]*\.dll', name, re.I):
            continue
        add(site / name, portable + 'Lib/site-packages/' + name)
print('Verifying extracted Python and simulated tracking...', flush=True)
test = work / 'Extracted app'
with zipfile.ZipFile(archive) as bundle:
    bundle.extractall(test)
native = test / 'NativeTracker'
command = [str(native / 'python/python.exe'), '-E', '-s', '-B', '-X', 'utf8', '-u']
subprocess.run(command + ['-c', 'import cv2_enumerate_cameras'], cwd=native, check=True, timeout=25)
# Verify package data and motion inference using only the bundled static frames.
with (work / 'worker-check.log').open('w') as log, subprocess.Popen(
        command + ['worker.py', '--await-start', '--test-avatar'], cwd=native,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log) as proc:
    timeout = threading.Timer(50, proc.kill)
    timeout.start()
    received = set()
    try:
        proc.stdin.write(b'610\n614\n401\n')
        proc.stdin.flush()
        for line in proc.stdout:
            if line.startswith(b'native:live'):
                received.add('live')
            if line.startswith(b'preview:'):
                received.add('preview')
            if line.startswith(b'['):
                size = len(json.loads(line))
                if size == 14:
                    received.add('face')
                elif size == 26:
                    received.add('arms')
            if line.startswith(b'hands:') and len(json.loads(line[6:])) == 54:
                received.add('hands')
            if len(received) == 5:
                break
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        timeout.cancel()
    if proc.returncode != 0 or len(received) != 5:
        print((work / 'worker-check.log').read_text(errors='replace')[-1500:], file=sys.stderr)
        raise RuntimeError('Test avatar failed: ' + str(sorted(received)))
    print('Test avatar passed:', ', '.join(sorted(received)))
'@ | & $python -I -S -B - $root $work $dotroot
    if ($LASTEXITCODE) { throw 'Portable archive verification failed.' }
    $complete = Join-Path $work 'Mimic-Connect-win-x64.zip'
    & $python -I -S -B "$PSScriptRoot\CheckConnectRelease.py" --portable $complete --version $Version
    if ($LASTEXITCODE) { throw 'Portable version or content validation failed.' }
    if ($Replace -and (Test-Path -LiteralPath $archive)) {
        [IO.File]::Replace($complete, $archive, (Join-Path $work 'previous.zip'))
    } else {
        [IO.File]::Move($complete, $archive)
    }
    Write-Output "$archive    $((Get-Item -LiteralPath $archive).Length) bytes"
    Write-Output "SHA-256    $((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash)"
} finally {
    $staged = (Get-Item -LiteralPath $work).FullName
    if ($staged -ne [IO.Path]::GetFullPath((Join-Path $root ".check\$tempName"))) {
        throw 'Unexpected staging directory.'
    }
    Remove-Item -LiteralPath $staged -Recurse -Force
}
