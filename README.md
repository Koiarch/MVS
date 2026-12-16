# Mimic Connect

Mimic Connect is the Windows x64 tracking companion for Mimic VTuber Studio. It runs a local MediaPipe and OpenCV worker for face, eye, mouth, arm and hand motion. The s&box game and editor are separate. You can build and test this project without either of them.

## Use Connect

[Download the Windows installer](https://github.com/Koiarch/MVS/releases/latest/download/Mimic-Connect-Setup.exe) and run it once, or extract the full portable ZIP and open `MimicConnect.exe`. Both include Python, .NET and the tracking models. Open Connect from the Start menu when needed. Minimizing keeps it in the tray.

The Tracking dashboard checks for Connect on this PC while it is open. If detection fails, check the Windows tray, close duplicate copies and make sure port 8080 is available. After a disconnect, reopen Connect. The game checks again automatically. A new camera session always requires your approval.

In the game's Tracking dashboard, choose Mimic Connect and try **Test avatar**. This runs inference on two synthetic frames. To use a camera, choose **Start webcam**, compare the six digits shown in both windows and click **Allow** only if you requested the session and both codes match. Stop from either window or the tray menu. Minimizing keeps the session running.

## Build on Windows x64

Install [uv](https://docs.astral.sh/uv/) and the x64 [.NET 11 SDK](https://dotnet.microsoft.com/download/dotnet/11.0) with matching Windows Desktop and ASP.NET Core runtimes. Use PowerShell from the repository root. Use a new checkout and a dedicated Python environment for release builds.

```powershell
& '.\Set up Webcam.cmd' --quiet
dotnet build .\Connect\MimicConnect.csproj -c Release
.\Tools\BuildConnect.ps1 -Version 1.1.0
```

Setup downloads managed Python 3.12, wheel dependencies and three model bundles. It verifies model hashes in `NativeTracker/setup.py`. The portable build generates its own test frames, assembles a self-contained runtime, extracts the archive and tests it without opening a camera. Run it again with `-Replace` to refresh the ZIP. The project by itself produces only the Windows host.

For a full protocol test, extract the ZIP, run `MimicConnect.exe --test-only` from the extracted directory and run this from the source root in a second PowerShell window. End the test process afterwards.

```powershell
.\NativeTracker\runtime\env\Scripts\python.exe -B Tests\check_connect.py
```

## Installer and updates

After building the portable archive, run the following with a new three-part version. Installer builds fetch the pinned Velopack tool and NuGet packages. The optional `-SigningThumbprint` parameter selects an available code-signing certificate.

```powershell
.\Tools\BuildInstaller.ps1 -Version 1.1.0
dotnet run --project Tools/InstallerCheck -- Releases/1.1.0
.\NativeTracker\runtime\env\Scripts\python.exe -I -S -B Tools/CheckConnectRelease.py Releases/1.1.0 --match-source
```

Use the same new semantic version for both build scripts. The installer checks use a temporary cache and a local feed to test upgrade, same-version, downgrade and corrupt-package behavior. The final command compares the release with the checkout. These commands neither install the app nor publish a release.

The installed app checks stable releases at [Koiarch/MVS](https://github.com/Koiarch/MVS/releases) on startup, every six hours and on request from the tray. A downloaded update applies on the next launch. Quit from the tray before reopening. The portable app has no automatic updater.

Review the six files in `Releases/<version>` together. Keep `Mimic-Connect-Setup.exe`, `Mimic-Connect-win-x64.zip`, `Mimic-Connect-Source.zip`, the full `.nupkg`, `releases.win.json` and `SHA256SUMS.txt` under their generated names. The checksum file covers all five artifacts. Review distribution rights and signing before publishing. Protect the GitHub release account. Checksums alone cannot authenticate a compromised feed.

Fork maintainers should change the update URL in `Connect/Updates.cs`, the app ID in the packer and update checks, and the application identity before distributing their own installer. Otherwise the official feed could replace a fork.

## Privacy and development

- `Connect/Program.cs` listens on `ws://localhost:8080/connect`. It rejects browser Origin headers. Local apps can still request a session. Never approve an unexpected code.
- `Connect/Session.cs` gates camera access and forwards tracking packets. The optional preview sends 192 × 144 RGBA frames to the local client. The test-only server refuses camera requests. The `mimic/1 status` handshake checks availability without launching a worker.
- After consent and successful calibration, Connect stores a hashed camera identifier and neutral tracking values in `%LOCALAPPDATA%\Koiarch\MimicConnect\calibration-v1.json` outside the installation. No camera images or approval decisions are saved. **Recalibrate** replaces the neutral values. To clear them, quit Connect and remove that file. If your previous camera is missing, select a replacement in Tracking.
- `Code/NativeCaptureWorker.cs` manages the child process. `NativeTracker/worker.py` runs capture and inference. `NativeTracker/motion.py` converts results to motion channels.
- For contributions, include a camera-free reproduction and relevant test results. Keep recordings, device identifiers, private paths, credentials and signing keys out of reports and commits.

## License

The original Mimic Connect host, shared worker launcher, tracking scripts, tests, build tools and documentation in the companion source archive are available under the [MIT License](LICENSE). Preserve the copyright and permission notice when redistributing copies or substantial portions.

## Third-party components

The source archive excludes s&box game content, Workshop assets, pretrained models, runtimes and compiled binaries. Dependencies retain their own terms. See `NativeTracker/requirements.txt`, the versioned model URLs and checksums in `NativeTracker/setup.py`, and `Connect/Velopack-LICENSE.txt`. Built packages include additional notices in `Notices` and the Python distribution.
