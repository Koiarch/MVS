using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using System.Net;
using System.Net.WebSockets;

namespace MimicConnect;

internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        bool testOnly = args is ["--test-only"];
#if MIMIC_INSTALLER
        // Let the installer's short-lived lifecycle hooks run even when the
        // tracker is open. They must never trigger a second startup update.
        if (!testOnly && args.Length != 0)
        {
            Velopack.VelopackApp.Build().SetAutoApplyOnStartup(false).Run();
            return 2;
        }
        // Check before Velopack scans staged packages. A second invocation
        // should reopen the existing tray window, never replace a live host.
        using var activate = new EventWaitHandle(false, EventResetMode.AutoReset,
            @"Local\Koiarch.MimicConnect.Activate", out bool firstInstance);
        if (!firstInstance)
        {
            if (!testOnly) activate.Set();
            return testOnly ? 1 : 0;
        }
        if (!testOnly)
        {
            try { Velopack.VelopackApp.Build().Run(); }
            catch (Exception error) when (error is IOException or InvalidDataException or
                UnauthorizedAccessException or System.ComponentModel.Win32Exception)
            {
                // For example, a missing Update.exe with a cached release should
                // leave the current build usable. Never retry apply mid-session.
                ConnectUpdates.StartupFailed = true;
            }
        }
#else
        if (!testOnly && args.Length != 0) return 2;
#endif
        if (!testOnly) ApplicationConfiguration.Initialize();
        var server = new ConnectServer(testOnly);
        var app = server.Build();
        try
        {
            if (testOnly)
            {
                app.Start();
                app.WaitForShutdown();
            }
            else
            {
                using var window = new ConnectWindow();
                server.Display = window.Display;
                // Create the window handle before accepting any requests.
                _ = window.Handle;
                Task.Run(() => app.StartAsync()).GetAwaiter().GetResult();
#if MIMIC_INSTALLER
                window.ListenForActivation(activate);
#endif
                Application.Run(window);
            }
            return 0;
        }
        catch (IOException)
        {
            if (!testOnly)
                MessageBox.Show("Could not open the local connection. Check whether Mimic Connect is already running.",
                    "Mimic Connect", MessageBoxButtons.OK, MessageBoxIcon.Information);
            return 1;
        }
        finally
        {
            server.Current?.End("stopped");
            Task.Run(async () =>
            {
                await app.StopAsync(TimeSpan.FromSeconds(4));
                await app.DisposeAsync();
            }).GetAwaiter().GetResult();
        }
    }
}

internal sealed class ConnectServer(bool testOnly)
{
    private const int Port = 8080;
    private Session? current;
    public Session? Current => Volatile.Read(ref current);
    public Action<Session?>? Display { get; set; }

    public WebApplication Build()
    {
        var builder = WebApplication.CreateSlimBuilder(new WebApplicationOptions
        {
            ContentRootPath = AppContext.BaseDirectory,
            Args = []
        });
        builder.Configuration.Sources.Clear();
        builder.Logging.ClearProviders();
        builder.WebHost.ConfigureKestrel(options =>
        {
            options.ListenLocalhost(Port);
            options.Limits.RequestHeadersTimeout = TimeSpan.FromSeconds(5);
            options.Limits.MaxConcurrentConnections = 12;
        });
        var app = builder.Build();
        app.UseWebSockets();
        app.Run(async context =>
        {
            var request = context.Request;
            if (request.Host.Value != $"localhost:{Port}" || request.Headers.ContainsKey("Origin"))
            {
                context.Response.StatusCode = 403;
                return;
            }
            if (request.Path.Value != "/connect" || request.QueryString.HasValue || !context.WebSockets.IsWebSocketRequest)
            {
                context.Response.StatusCode = 404;
                return;
            }
            using var socket = await context.WebSockets.AcceptWebSocketAsync();
            using var session = new Session(socket, testOnly, s => Display?.Invoke(s));
            if (Interlocked.CompareExchange(ref current, session, null) != null)
            {
                await session.Finish("busy");
                return;
            }
            try
            {
                using var shutdown = app.Lifetime.ApplicationStopping.Register(() => session.End("stopped"));
                await session.Run();
            }
            finally
            {
                Display?.Invoke(null);
                Interlocked.Exchange(ref current, null);
            }
        });
        return app;
    }
}
