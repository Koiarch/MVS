#if MIMIC_INSTALLER
using Velopack;
using Velopack.Exceptions;
using Velopack.Sources;

namespace MimicConnect;

#if !MIMIC_UPDATE_TEST
internal sealed partial class ConnectWindow
{
    internal void ListenForActivation(EventWaitHandle activate)
    {
        var listener = ThreadPool.RegisterWaitForSingleObject(activate, (_, _) =>
        {
            try { BeginInvoke(Restore); }
            catch (InvalidOperationException) { /* Window already closed. */ }
        }, null, Timeout.Infinite, false);
        FormClosed += (_, _) => listener.Unregister(null);
    }

    private void AddUpdateControls()
    {
        void Unavailable()
        {
            ClientSize = new Size(524, 394);
            AddText(new Label { Text = "Updates unavailable · Repair Connect with the installer" }, 351, 28, 9, Quiet, false);
        }
        if (ConnectUpdates.StartupFailed)
        {
            Unavailable();
            return;
        }
        UpdateManager manager;
        string caption;
        try
        {
            manager = new UpdateManager(new GithubSource("https://github.com/Koiarch/MVS", null, false),
                new UpdateOptions { AllowVersionDowngrade = false, MaximumDeltasBeforeFallback = -1 });
            if (!manager.IsInstalled || manager.IsPortable) return;
            caption = $"v{manager.CurrentVersion}   ·   ";
        }
        catch (Exception)
        {
            // A damaged install or unreadable update cache must not prevent tracking.
            Unavailable();
            return;
        }
        var updateLifetime = new CancellationTokenSource();
        var cancel = updateLifetime.Token;
        var updateTimer = new System.Windows.Forms.Timer { Interval = 6 * 60 * 60 * 1000 };
        var checkNow = new ToolStripMenuItem("Check for updates");
        var updateStatus = new Label();
        bool checking = false, ready = false;
        ClientSize = new Size(524, 394);
        AddText(updateStatus, 351, 28, 9, Quiet, false);
        updateStatus.Text = caption + "Automatic updates on";
        menu.Items.Add(checkNow);
        menu.Items.Add(new ToolStripSeparator());
        async Task CheckAsync()
        {
            if (checking || ready || cancel.IsCancellationRequested) return;
            checking = true;
            checkNow.Enabled = false;
            updateStatus.Text = caption + "Checking GitHub for updates…";
            try
            {
                // Capture the running WinForms context for progress only. Reading
                // package metadata and hashing large downloads belong off the UI thread.
                var progress = new Progress<int>(p =>
                {
                    if (checking && !cancel.IsCancellationRequested)
                        updateStatus.Text = caption + $"Downloading update   {p}%";
                });
                ready = await Task.Run(() => ConnectUpdates.StageAsync(manager, progress, cancel), cancel);
                if (cancel.IsCancellationRequested) return;
                updateStatus.Text = caption + (ready ? "Update ready · Quit and reopen to apply" : "Up to date");
                if (ready)
                {
                    updateTimer.Stop();
                    checkNow.Text = "Update ready on next launch";
                }
            }
            catch (Exception error)
            {
                if (cancel.IsCancellationRequested) return;
                updateStatus.Text = caption + (error switch
                {
                    InvalidDataException or ChecksumFailedException => "Update failed verification · Will retry",
                    IOException or UnauthorizedAccessException => "Check update folder access and free space",
                    _ => "Update unavailable · Will retry later"
                });
            }
            finally
            {
                checking = false;
                if (!cancel.IsCancellationRequested) checkNow.Enabled = !ready;
            }
        }
        checkNow.Click += async (_, _) => { Restore(); await CheckAsync(); };
        updateTimer.Tick += async (_, _) => await CheckAsync();
        Shown += async (_, _) => { updateTimer.Start(); await CheckAsync(); };
        FormClosed += (_, _) =>
        {
            updateTimer.Dispose();
            updateLifetime.Cancel();
            updateLifetime.Dispose();
        };
    }
}

#endif

internal static class ConnectUpdates
{
    internal static bool StartupFailed { get; set; }

    internal static async Task<bool> StageAsync(UpdateManager manager, IProgress<int> progress, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        if (!manager.IsInstalled || manager.IsPortable || manager.AppId != "MimicConnect")
            return false;
        // A pending package can remain after a postponed or unsuccessful startup
        // update. Report it even offline and do not download it a second time.
        if (manager.UpdatePendingRestart is { } cached)
        {
            ValidatePackage(manager, cached);
            return true;
        }
        var update = await manager.CheckForUpdatesAsync().WaitAsync(TimeSpan.FromMinutes(2), token);
        token.ThrowIfCancellationRequested();
        if (update == null) return false;
        var asset = update.TargetFullRelease;
        ValidatePackage(manager, asset);
        if (asset.SHA256?.Length != 64 || !asset.SHA256.All(Uri.IsHexDigit))
            throw new InvalidDataException("Invalid Mimic Connect update checksum.");
        // Velopack verifies the hash before staging. Never call Apply or Restart
        // here, even when the user requested an immediate check from the tray.
        await manager.DownloadUpdatesAsync(update, progress.Report, token);
        token.ThrowIfCancellationRequested();
        var staged = manager.UpdatePendingRestart;
        if (staged == null || staged.FileName != asset.FileName || staged.Size != asset.Size)
            throw new InvalidDataException("Mimic Connect update was not staged.");
        ValidatePackage(manager, staged);
        return true;
    }

    private static void ValidatePackage(UpdateManager manager, VelopackAsset asset)
    {
        if (asset.PackageId != "MimicConnect" || asset.Type != VelopackAssetType.Full ||
            asset.Version == null || asset.Version.IsPrerelease || asset.Version.HasMetadata ||
            asset.Version <= manager.CurrentVersion || asset.Size <= 0 ||
            asset.FileName != $"MimicConnect-{asset.Version}-full.nupkg")
            throw new InvalidDataException("Invalid Mimic Connect update metadata.");
    }
}
#endif
