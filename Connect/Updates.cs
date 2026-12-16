#if MIMIC_INSTALLER
using Velopack;
using Velopack.Sources;

namespace MimicConnect;

#if !MIMIC_UPDATE_TEST
internal sealed partial class ConnectWindow
{
    private readonly CancellationTokenSource updateLifetime = new();
    private readonly System.Windows.Forms.Timer updateTimer = new() { Interval = 6 * 60 * 60 * 1000 };
    private readonly ToolStripMenuItem checkNow = new("Check for updates");
    private readonly Label updateStatus = new();
    private bool checking;

    private void AddUpdateControls()
    {
        var manager = new UpdateManager(new GithubSource("https://github.com/Koiarch/MVS", null, false));
        if (!manager.IsInstalled || manager.IsPortable) return;
        var caption = $"v{manager.CurrentVersion}   ·   ";
        ClientSize = new Size(524, 394);
        AddText(updateStatus, 351, 28, 9, Quiet, false);
        updateStatus.Text = caption + "Automatic updates on";
        menu.Items.Add(checkNow);
        menu.Items.Add(new ToolStripSeparator());
        var progress = new Progress<int>(p =>
        {
            if (checking && !IsDisposed) updateStatus.Text = caption + $"Downloading update   {p}%";
        });
        async Task CheckAsync()
        {
            if (checking || updateLifetime.IsCancellationRequested || manager.UpdatePendingRestart != null) return;
            checking = true;
            checkNow.Enabled = false;
            updateStatus.Text = caption + "Checking GitHub for updates…";
            var cancel = updateLifetime.Token;
            try
            {
                bool pending = await ConnectUpdates.StageAsync(manager, progress, cancel);
                if (cancel.IsCancellationRequested) return;
                updateStatus.Text = caption + (pending ? "Update ready · Applies next time Connect opens" : "Up to date");
                if (pending)
                {
                    updateTimer.Stop();
                    checkNow.Text = "Update ready on next launch";
                }
            }
            catch (Exception)
            {
                if (!cancel.IsCancellationRequested)
                    updateStatus.Text = caption + "Update unavailable · Will retry later";
            }
            finally
            {
                checking = false;
                if (!cancel.IsCancellationRequested) checkNow.Enabled = manager.UpdatePendingRestart == null;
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
    internal static async Task<bool> StageAsync(UpdateManager manager, IProgress<int> progress, CancellationToken token)
    {
        var update = await manager.CheckForUpdatesAsync().WaitAsync(token);
        if (update == null) return false;
        var asset = update.TargetFullRelease;
        if (asset.PackageId != "MimicConnect" || asset.Version.IsPrerelease ||
            asset.Version <= manager.CurrentVersion || asset.SHA256?.Length != 64 ||
            !asset.SHA256.All(Uri.IsHexDigit) || asset.Size <= 0)
            throw new InvalidDataException("Invalid Mimic Connect update metadata.");
        // Velopack checks the package hash and applies the staged version at next startup.
        await manager.DownloadUpdatesAsync(update, progress.Report, token);
        return true;
    }
}
#endif
