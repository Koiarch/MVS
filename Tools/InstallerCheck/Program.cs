using MimicConnect;
using Velopack;
using Velopack.Locators;
using System.Text.Json;

if (args.Length != 1) throw new ArgumentException("Supply a local release directory.");
var feed = Path.GetFullPath(args[0]);
var manifest = File.ReadAllText(Path.Combine(feed, "releases.win.json"));
using var doc = JsonDocument.Parse(manifest);
var asset = doc.RootElement.GetProperty("Assets")[0];
var version = asset.GetProperty("Version").GetString()!;
var package = asset.GetProperty("FileName").GetString()!;
if (package != $"MimicConnect-{version}-full.nupkg") throw new InvalidDataException(package);
var work = Directory.CreateTempSubdirectory("mimic-update-test-");
try
{
    async Task Check(string source, string current, bool expected)
    {
        var cache = work.CreateSubdirectory(Guid.NewGuid().ToString("N"));
        var locator = new TestVelopackLocator("MimicConnect", current, cache.FullName, null!);
        var manager = new UpdateManager(source, null, locator);
        var staged = await ConnectUpdates.StageAsync(manager, new Progress<int>(), CancellationToken.None);
        if (staged != expected || (manager.UpdatePendingRestart?.Version.ToString() == version) != expected)
            throw new InvalidDataException($"Unexpected update from {current} to {version}");
        Console.WriteLine($"{current} -> {version} staged={staged}");
    }
    await Check(feed, "0.0.0", true);
    await Check(feed, version, false);
    await Check(feed, "9999.0.0", false);
    var broken = work.CreateSubdirectory("invalid");
    File.WriteAllText(Path.Combine(broken.FullName, "releases.win.json"), manifest);
    File.WriteAllText(Path.Combine(broken.FullName, package), "truncated");
    try
    {
        await Check(broken.FullName, "0.0.0", true);
        throw new Exception("Corrupt package accepted.");
    }
    catch (Exception ex) when (ex.GetType().Name == "ChecksumFailedException")
    {
        Console.WriteLine("Rejected corrupt package.");
    }
}
finally
{
    work.Delete(true);
}
