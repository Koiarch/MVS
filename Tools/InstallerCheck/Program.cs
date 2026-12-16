using MimicConnect;
using Velopack;
using Velopack.Exceptions;
using Velopack.Locators;
using System.Text.Json;
using System.Text.Json.Nodes;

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
    var offline = work.CreateSubdirectory("offline");
    async Task Check(string source, string current, bool expected, string appId = "MimicConnect", CancellationToken cancel = default)
    {
        var cache = work.CreateSubdirectory(Guid.NewGuid().ToString("N"));
        UpdateManager Manager(string path, string installedVersion) =>
            new(path, null, new TestVelopackLocator(appId, installedVersion, cache.FullName, null!));
        var manager = Manager(source, current);
        var staged = await ConnectUpdates.StageAsync(manager, new Progress<int>(), cancel);
        if (staged != expected || (expected ? manager.UpdatePendingRestart?.Version.ToString() != version :
            manager.UpdatePendingRestart != null || cache.GetFiles("*.nupkg").Length != 0))
            throw new InvalidOperationException($"Unexpected update from {current} to {version}");
        Console.WriteLine($"{appId} {current} -> {version} staged={staged}");
        if (!staged) return;

        // Simulate restarting before and after applying the package. Reuse the
        // same isolated cache with a fresh manager, never a real installation.
        var file = Path.Combine(cache.FullName, package);
        var stamp = File.GetLastWriteTimeUtc(file);
        if (!await ConnectUpdates.StageAsync(Manager(offline.FullName, current), new Progress<int>(), cancel)
            || File.GetLastWriteTimeUtc(file) != stamp)
            throw new InvalidDataException("Did not reuse the staged update while offline.");
        if (await ConnectUpdates.StageAsync(Manager(source, version), new Progress<int>(), cancel))
            throw new InvalidDataException("Re-staged the same release after an upgrade.");
        Console.WriteLine("Reused staged package offline and skipped it after simulated upgrade.");
    }
    await Check(feed, "0.0.0", true);
    await Check(feed, version, false);
    await Check(feed, "9999.0.0", false);
    await Check(feed, "0.0.0", false, "AnotherApp");
    try
    {
        await Check(feed, "0.0.0", false, cancel: new CancellationToken(true));
        throw new Exception("Ignored cancellation.");
    }
    catch (OperationCanceledException) { Console.WriteLine("Respected cancellation."); }

    foreach (var (key, value) in new[] {
        ("PackageId", "AnotherApp"), ("SHA256", new string('x', 64)),
        ("FileName", "UnexpectedFile.nupkg"), ("Version", "1.0.0-beta.1")
    })
    {
        var invalid = work.CreateSubdirectory(key);
        var malformed = JsonNode.Parse(manifest)!;
        malformed["Assets"]![0]![key] = value;
        File.WriteAllText(Path.Combine(invalid.FullName, "releases.win.json"), malformed.ToJsonString());
        try
        {
            await Check(invalid.FullName, "0.0.0", false);
        }
        catch (InvalidDataException) { Console.WriteLine($"Rejected invalid {key}."); }
    }
    var broken = work.CreateSubdirectory("invalid");
    File.WriteAllText(Path.Combine(broken.FullName, "releases.win.json"), manifest);
    File.WriteAllText(Path.Combine(broken.FullName, package), "truncated");
    try
    {
        await Check(broken.FullName, "0.0.0", true);
        throw new Exception("Corrupt package accepted.");
    }
    catch (ChecksumFailedException)
    {
        Console.WriteLine("Rejected corrupt package.");
    }
}
finally
{
    work.Delete(true);
}
