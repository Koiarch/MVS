using System.Net.WebSockets;
using System.Security.Cryptography;
using System.Text;
using System.Threading.Channels;

namespace MimicConnect;

internal sealed class Session(WebSocket socket, bool testOnly, Action<Session> display) : IDisposable
{
    private readonly CancellationTokenSource stop = new();
    private readonly TaskCompletionSource consent = new(TaskCreationOptions.RunContinuationsAsynchronously);
    private readonly Channel<string> commands = Channel.CreateBounded<string>(32);
    private readonly byte[] buffer = new byte[512];
    private string? reason;
    private bool camera;
    public string? Challenge { get; private set; }
    public bool Camera => camera;
    public bool Ended => stop.IsCancellationRequested;

    public void Allow()
    {
        if (Challenge != null && !Ended) consent.TrySetResult();
    }

    public void End(string code)
    {
        if (Interlocked.CompareExchange(ref reason, code, null) == null) stop.Cancel();
    }

    public async Task Run()
    {
        Task? receiving = null;
        using var heartbeat = new CancellationTokenSource();
        using var expired = heartbeat.Token.Register(() => End("timeout"));
        try
        {
            var handshake = Read();
            receiving = handshake;
            string? request = await handshake.WaitAsync(TimeSpan.FromSeconds(5), stop.Token);
            // Discovery never starts a worker, displays a prompt or grants permission.
            if (request == "mimic/1 status")
            {
                End("ready");
                return;
            }
            camera = !testOnly && request == "mimic/1 camera";
            if (!camera && request != "mimic/1 test")
            {
                End("denied");
                return;
            }
            heartbeat.CancelAfter(TimeSpan.FromSeconds(10));
            receiving = ReceiveCommands(heartbeat);
            if (camera)
            {
                Challenge = RandomNumberGenerator.GetInt32(100000, 1000000).ToString();
                await SendText("confirm:" + Challenge);
                display(this);
                await consent.Task.WaitAsync(TimeSpan.FromSeconds(45), stop.Token);
                Challenge = null;
            }
            stop.Token.ThrowIfCancellationRequested();
            display(this);
            if (!Worker.TryFind(camera, out var worker))
            {
                End("setup");
                return;
            }
            await worker.Run(commands.Reader, Forward, stop.Token);
            End("worker");
        }
        catch (TimeoutException) { End("timeout"); }
        catch (OperationCanceledException) { End("timeout"); }
        catch (WebSocketException) { End("stopped"); }
        catch (Exception) { End("worker"); }
        finally
        {
            End("stopped");
            await Finish(reason!, receiving);
        }
    }

    // A single receive loop also watches for disconnect during confirmation,
    // model initialization and blocked camera reads.
    private async Task ReceiveCommands(CancellationTokenSource heartbeat)
    {
        try
        {
            while (!Ended)
            {
                string? message = await Read();
                if (message is null or "stop") break;
                if (message == "ping")
                {
                    heartbeat.CancelAfter(TimeSpan.FromSeconds(10));
                    continue;
                }
                if (!ValidCommands(message) || !commands.Writer.TryWrite(message))
                {
                    End("denied");
                    return;
                }
            }
        }
        catch (Exception) { /* Connection lost. */ }
        finally { End("stopped"); }
    }

    private static bool ValidCommands(string message)
    {
        if (message.EndsWith('\n')) message = message[..^1];
        foreach (string line in message.Split('\n'))
        {
            var code = line.AsSpan();
            if (code.EndsWith("\r")) code = code[..^1];
            if (code.Length != 3 || code.ContainsAnyExceptInRange('0', '9') || !int.TryParse(code, out int n) ||
                n is not (400 or 401 or >= 500 and <= 531 or >= 610 and <= 614 or >= 620 and <= 628)) return false;
        }
        return true;
    }

    private async Task<string?> Read()
    {
        int count = 0;
        while (count < buffer.Length)
        {
            var result = await socket.ReceiveAsync(buffer.AsMemory(count), CancellationToken.None);
            if (result.MessageType == WebSocketMessageType.Close) return null;
            if (result.MessageType != WebSocketMessageType.Text) break;
            count += result.Count;
            if (result.EndOfMessage) return Encoding.ASCII.GetString(buffer, 0, count);
        }
        return "";
    }

    private readonly byte[] pixels = new byte[192 * 144 * 4];
    private Task Forward(string line)
    {
        if (line.StartsWith("preview:", StringComparison.Ordinal))
        {
            if (Convert.TryFromBase64Chars(line.AsSpan(8), pixels, out int count) && count == pixels.Length)
                return Send(pixels, WebSocketMessageType.Binary);
        }
        else if (line.StartsWith('[') || line.StartsWith("native:", StringComparison.Ordinal) ||
                 line.StartsWith("stats:", StringComparison.Ordinal) || line.StartsWith("hands:", StringComparison.Ordinal) ||
                 line.StartsWith("devices:", StringComparison.Ordinal)) return SendText(line);
        return Task.CompletedTask;
    }

    private Task SendText(string text) => Send(Encoding.UTF8.GetBytes(text), WebSocketMessageType.Text);
    private async Task Send(ReadOnlyMemory<byte> bytes, WebSocketMessageType type)
    {
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(2));
        await socket.SendAsync(bytes, type, true, timeout.Token);
    }

    public async Task Finish(string code, Task? receiving = null)
    {
        try
        {
            if (socket.State == WebSocketState.Open)
                await SendText(code == "ready" ? "mimic/1 ready" : "error:" + code);
            using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(1));
            await socket.CloseOutputAsync(WebSocketCloseStatus.NormalClosure, code, timeout.Token);
            // Drain an in-flight handshake on busy reconnects. Closing a TCP
            // connection with unread data can discard both the error and close.
            timeout.CancelAfter(TimeSpan.FromMilliseconds(350));
            if (receiving != null) await receiving.WaitAsync(timeout.Token);
            while (socket.State == WebSocketState.CloseSent)
                if (await Read().WaitAsync(timeout.Token) == null) break;
        }
        catch (Exception) { socket.Abort(); }
    }

    public void Dispose() => stop.Dispose();
}
