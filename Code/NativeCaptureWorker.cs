#if STANDALONE || MIMIC_CONNECT_HOST
#nullable enable
using System;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using System.Diagnostics;
using System.Text;
using System.Threading.Channels;

namespace MimicConnect;

internal sealed class Worker
{
    private readonly ProcessStartInfo start;
    private Worker(string python, string root, bool camera)
    {
        start = new ProcessStartInfo(python)
        {
            WorkingDirectory = root,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardInputEncoding = Encoding.ASCII,
            StandardOutputEncoding = Encoding.UTF8,
            Arguments = "-E -s -B -X utf8 -u worker.py --await-start " + (camera ? "--capture" : "--test-avatar")
        };
#if MIMIC_CONNECT_HOST
        if (camera) start.Arguments += " --remember-calibration";
#endif
    }

    public static bool TryFind(bool camera, out Worker worker)
    {
        string basePath = AppContext.BaseDirectory;
#if STANDALONE
        // Exported games can load their managed runtime from a bin subdirectory.
        // Only trust the folder staged beside the executable, never the current directory.
        if (Environment.ProcessPath is not { } exe || Path.GetDirectoryName(exe) is not { } dir)
        {
            worker = null!;
            return false;
        }
        basePath = Path.Combine(dir, "MimicTracking");
#endif
        string root = Path.Combine(basePath, "NativeTracker");
        string python = Path.Combine(root, "python", "python.exe");
        if (!File.Exists(python)) python = Path.Combine(root, "runtime", "env", "Scripts", "python.exe");
        worker = new Worker(python, root, camera);
        return File.Exists(python) && File.Exists(Path.Combine(root, "worker.py")) &&
            File.Exists(Path.Combine(root, "motion.py")) &&
            File.Exists(Path.Combine(root, "models", "face_landmarker.task")) &&
            File.Exists(Path.Combine(root, "models", "pose_landmarker_lite.task")) &&
            File.Exists(Path.Combine(root, "models", "hand_landmarker.task")) &&
            (camera || (File.Exists(Path.Combine(basePath, "Preview", "Studio.png")) &&
                        File.Exists(Path.Combine(basePath, "Preview", "Speech.png"))));
    }

    public async Task Run(ChannelReader<string> commands, Func<string, Task> forward, CancellationToken stop)
    {
        stop.ThrowIfCancellationRequested();
        using var child = Process.Start(start) ?? throw new IOException("Could not start tracker");
        using var lifetime = CancellationTokenSource.CreateLinkedTokenSource(stop);
        var errorDrain = child.StandardError.BaseStream.CopyToAsync(Stream.Null);
        Task? writer = null;
        try
        {
            var output = child.StandardOutput;
            string? boot = await output.ReadLineAsync().WaitAsync(TimeSpan.FromSeconds(12), stop);
            if (boot != "native:boot") return;
            stop.ThrowIfCancellationRequested();
            await forward(boot);
            // No client input reaches the process until native:boot, including
            // any early 610 in the bounded settings queue.
            writer = Write(commands, child.StandardInput, lifetime.Token);
            while (!stop.IsCancellationRequested)
            {
                Task<string?> next = output.ReadLineAsync();
                var done = await Task.WhenAny(next, writer).WaitAsync(TimeSpan.FromSeconds(20), stop);
                if (done == writer || await next is not { } line) return;
                await forward(line);
            }
        }
        finally
        {
            lifetime.Cancel();
            // EOF is the native worker's shutdown signal. A wedged Windows camera
            // driver or Python import must not keep a session alive indefinitely.
            try
            {
                await child.StandardInput.BaseStream.DisposeAsync().AsTask().WaitAsync(TimeSpan.FromMilliseconds(300));
                await child.WaitForExitAsync().WaitAsync(TimeSpan.FromMilliseconds(500));
            }
            catch (Exception)
            {
                if (!child.HasExited)
                {
                    child.Kill(entireProcessTree: true);
                    await child.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(1));
                }
            }
            try { await Task.WhenAll(writer ?? Task.CompletedTask, errorDrain); }
            catch (Exception) { /* Pipes closed during shutdown. */ }
        }
    }

    private static async Task Write(ChannelReader<string> commands, StreamWriter pipe, CancellationToken stop)
    {
        await foreach (var message in commands.ReadAllAsync(stop))
        {
            stop.ThrowIfCancellationRequested();
            await pipe.WriteLineAsync(message.AsMemory(), stop);
            await pipe.FlushAsync(stop);
        }
    }
}
#endif
