using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Net.Http;
using System.Text;
using System.Text.Json;

namespace ITGmaniaLauncher.Services;

public sealed record UpdateProgress(int Percent, string Message, bool IsIndeterminate = false);

public sealed class UpdateService
{
    private static readonly HttpClient DownloadClient = CreateDownloadClient();

    private static readonly string[] RequiredForkMarkers =
    [
        "ThemeInfo.ini",
        Path.Combine("BGAnimations", "ScreenSelectMusic overlay", "TopSearchBar.lua"),
        Path.Combine("BGAnimations", "ScreenSelectMusic overlay", "RotationManagerOverlay.lua"),
        Path.Combine("companion", "Data", "itgmania_rotation_launcher.py"),
    ];

    private static HttpClient CreateDownloadClient()
    {
        var client = new HttpClient { Timeout = TimeSpan.FromMinutes(15) };
        client.DefaultRequestHeaders.UserAgent.ParseAdd("ITGmania-Launcher/1.1");
        return client;
    }

    public static bool IsItgmaniaRunning()
    {
        return Process.GetProcessesByName("ITGmania").Length > 0;
    }

    /// <summary>
    /// Installs or updates official ITGmania and/or the Simply Love custom fork.
    /// Returns the resolved ITGmania installation root directory.
    /// </summary>
    public async Task<string> InstallUpdatesAsync(
        VersionStatus status,
        IProgress<UpdateProgress> progress,
        CancellationToken ct = default)
    {
        if (IsItgmaniaRunning())
            throw new InvalidOperationException("ITGmania is currently running. Please close ITGmania before installing updates.");

        var tempStaging = Path.Combine(Path.GetTempPath(), "ITGmaniaLauncher_Staging");
        Directory.CreateDirectory(tempStaging);

        var targetItgRoot = status.ItgRoot;

        // 1. Install or upgrade official ITGmania Engine first (if missing or outdated)
        if (status.EngineUpdateAvailable)
        {
            // Fresh installs prefer the full installer (includes default starter songs); upgrades prefer no-songs
            var dlUrl = !status.IsEngineInstalled ? status.EngineFreshInstallerUrl : status.EngineInstallerUrl;
            var fileName = !status.IsEngineInstalled ? status.EngineFreshInstallerName : status.EngineInstallerName;

            if (string.IsNullOrWhiteSpace(dlUrl))
                throw new InvalidOperationException("No Windows installer asset found for the latest ITGmania release.");

            if (string.IsNullOrWhiteSpace(fileName))
                fileName = $"ITGmania-{status.LatestEngineVersion}-Windows.exe";

            var installerPath = Path.Combine(tempStaging, fileName);

            var actionLabel = !status.IsEngineInstalled ? "Downloading ITGmania" : "Downloading ITGmania update";
            progress.Report(new UpdateProgress(5, $"{actionLabel} {status.LatestEngineVersion}..."));
            await DownloadFileWithProgressAsync(dlUrl, installerPath, 5, 50, $"{actionLabel} {status.LatestEngineVersion}", progress, ct);

            progress.Report(new UpdateProgress(55, "Running official ITGmania installer (complete setup to continue)...", IsIndeterminate: true));
            using var proc = Process.Start(new ProcessStartInfo
            {
                FileName = installerPath,
                UseShellExecute = true,
            }) ?? throw new InvalidOperationException("Failed to start the ITGmania installer.");

            await proc.WaitForExitAsync(ct);

            try { File.Delete(installerPath); } catch { }

            // Re-discover where the user installed ITGmania (registry or standard folders)
            targetItgRoot = PathsConfig.ResolveItgRoot();
            if (!PathsConfig.HasItgmaniaExe(targetItgRoot))
            {
                throw new InvalidOperationException(
                    "ITGmania installation was not detected after the installer closed. " +
                    "If you cancelled setup, click the install button again when ready.");
            }
            PathsConfig.SaveItgRoot(targetItgRoot);
        }

        // 2. Apply Simply Love Fork (always re-applied after an engine install/upgrade so custom overlays stay intact)
        if ((status.ForkUpdateAvailable || status.EngineUpdateAvailable) && !string.IsNullOrWhiteSpace(status.LatestForkSha))
        {
            if (!PathsConfig.HasItgmaniaExe(targetItgRoot))
                throw new InvalidOperationException($"ITGmania was not found at '{targetItgRoot}'. Install ITGmania first.");

            var stagingRoot = Path.Combine(targetItgRoot, "Data", "_staging");
            Directory.CreateDirectory(stagingRoot);

            var zipUrl = $"https://github.com/{PathsConfig.ForkRepo}/archive/{status.LatestForkSha}.zip";
            var zipPath = Path.Combine(stagingRoot, $"fork_{status.ShortLatestSha}.zip");
            var extractDir = Path.Combine(stagingRoot, $"fork_extract_{DateTimeOffset.UtcNow.ToUnixTimeMilliseconds()}");
            var stagedTheme = Path.Combine(stagingRoot, $"theme_stage_{DateTimeOffset.UtcNow.ToUnixTimeMilliseconds()}");
            var prevThemeBackup = Path.Combine(stagingRoot, $"theme_prev_{DateTimeOffset.UtcNow.ToUnixTimeMilliseconds()}");

            try
            {
                var dlStart = status.EngineUpdateAvailable ? 60 : 10;
                var dlEnd = status.EngineUpdateAvailable ? 85 : 70;
                progress.Report(new UpdateProgress(dlStart, $"Downloading Simply Love fork ({status.ShortLatestSha})..."));
                await DownloadFileWithProgressAsync(zipUrl, zipPath, dlStart, dlEnd, "Downloading Simply Love fork", progress, ct);

                progress.Report(new UpdateProgress(88, "Extracting and validating theme package..."));
                SafeExtractZip(zipPath, extractDir);

                var archiveRoot = LocateArchiveRoot(extractDir);
                foreach (var marker in RequiredForkMarkers)
                {
                    if (!File.Exists(Path.Combine(archiveRoot, marker)))
                        throw new InvalidOperationException($"Update archive validation failed: missing '{marker}'.");
                }

                // Assemble clean Simply Love theme folder in staging
                progress.Report(new UpdateProgress(92, "Applying Simply Love theme cleanly..."));
                Directory.CreateDirectory(stagedTheme);
                foreach (var dir in Directory.GetDirectories(archiveRoot))
                {
                    var name = Path.GetFileName(dir);
                    if (PathsConfig.ExcludeThemeDirs.Contains(name)) continue;
                    CopyDirectory(dir, Path.Combine(stagedTheme, name));
                }
                foreach (var file in Directory.GetFiles(archiveRoot))
                {
                    var name = Path.GetFileName(file);
                    if (PathsConfig.ExcludeThemeFiles.Contains(name)) continue;
                    File.Copy(file, Path.Combine(stagedTheme, name), overwrite: true);
                }

                // Atomic swap with rollback protection
                var themeDest = Path.Combine(targetItgRoot, "Themes", "Simply Love");
                Directory.CreateDirectory(Path.Combine(targetItgRoot, "Themes"));
                var movedOld = false;
                try
                {
                    if (Directory.Exists(themeDest))
                    {
                        Directory.Move(themeDest, prevThemeBackup);
                        movedOld = true;
                    }
                    Directory.Move(stagedTheme, themeDest);
                }
                catch
                {
                    if (movedOld && Directory.Exists(prevThemeBackup) && !Directory.Exists(themeDest))
                    {
                        try { Directory.Move(prevThemeBackup, themeDest); } catch { }
                    }
                    throw;
                }

                if (Directory.Exists(prevThemeBackup))
                {
                    try { Directory.Delete(prevThemeBackup, recursive: true); } catch { }
                }

                // Update companion Data scripts without touching daily_rotation_state.json or fork_update_state.json
                progress.Report(new UpdateProgress(96, "Installing companion scripts..."));
                var compData = Path.Combine(archiveRoot, "companion", "Data");
                var dataDest = Path.Combine(targetItgRoot, "Data");
                Directory.CreateDirectory(dataDest);
                if (Directory.Exists(compData))
                {
                    foreach (var file in Directory.GetFiles(compData))
                    {
                        var destFile = Path.Combine(dataDest, Path.GetFileName(file));
                        File.Copy(file, destFile, overwrite: true);
                    }
                }

                WriteUpdatedState(targetItgRoot, status);
                PathsConfig.SaveItgRoot(targetItgRoot);
                progress.Report(new UpdateProgress(100, "Installation complete!"));
            }
            finally
            {
                try { if (File.Exists(zipPath)) File.Delete(zipPath); } catch { }
                try { if (Directory.Exists(extractDir)) Directory.Delete(extractDir, recursive: true); } catch { }
                try { if (Directory.Exists(stagedTheme)) Directory.Delete(stagedTheme, recursive: true); } catch { }
            }
        }

        return targetItgRoot;
    }

    private static async Task DownloadFileWithProgressAsync(
        string url,
        string destinationPath,
        int startPct,
        int endPct,
        string label,
        IProgress<UpdateProgress> progress,
        CancellationToken ct)
    {
        using var resp = await DownloadClient.GetAsync(url, HttpCompletionOption.ResponseHeadersRead, ct);
        resp.EnsureSuccessStatusCode();

        var totalBytes = resp.Content.Headers.ContentLength ?? -1L;
        await using var input = await resp.Content.ReadAsStreamAsync(ct);
        await using var output = new FileStream(destinationPath, FileMode.Create, FileAccess.Write, FileShare.None, 65536, useAsync: true);

        var buffer = new byte[65536];
        long readTotal = 0;
        int read;
        var lastReport = DateTime.UtcNow;

        while ((read = await input.ReadAsync(buffer, ct)) > 0)
        {
            await output.WriteAsync(buffer.AsMemory(0, read), ct);
            readTotal += read;

            if ((DateTime.UtcNow - lastReport).TotalMilliseconds >= 120)
            {
                lastReport = DateTime.UtcNow;
                if (totalBytes > 0)
                {
                    var frac = (double)readTotal / totalBytes;
                    var pct = startPct + (int)Math.Round(frac * (endPct - startPct));
                    var mbDone = readTotal / (1024.0 * 1024.0);
                    var mbTotal = totalBytes / (1024.0 * 1024.0);
                    progress.Report(new UpdateProgress(pct, $"{label}... {mbDone:F1} / {mbTotal:F1} MB"));
                }
                else
                {
                    var mbDone = readTotal / (1024.0 * 1024.0);
                    progress.Report(new UpdateProgress(startPct, $"{label}... {mbDone:F1} MB", IsIndeterminate: true));
                }
            }
        }
    }

    private static void SafeExtractZip(string zipPath, string destDir)
    {
        Directory.CreateDirectory(destDir);
        var fullDest = Path.GetFullPath(destDir);
        if (!fullDest.EndsWith(Path.DirectorySeparatorChar))
            fullDest += Path.DirectorySeparatorChar;

        using var archive = ZipFile.OpenRead(zipPath);
        foreach (var entry in archive.Entries)
        {
            if (string.IsNullOrEmpty(entry.FullName)) continue;
            var targetPath = Path.GetFullPath(Path.Combine(destDir, entry.FullName));
            if (!targetPath.StartsWith(fullDest, StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException($"Unsafe archive path: {entry.FullName}");

            if (entry.FullName.EndsWith('/') || entry.FullName.EndsWith('\\'))
            {
                Directory.CreateDirectory(targetPath);
            }
            else
            {
                var dir = Path.GetDirectoryName(targetPath);
                if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
                entry.ExtractToFile(targetPath, overwrite: true);
            }
        }
    }

    private static string LocateArchiveRoot(string extractDir)
    {
        var dirs = Directory.GetDirectories(extractDir);
        return dirs.Length == 1 ? dirs[0] : extractDir;
    }

    private static void CopyDirectory(string sourceDir, string destDir)
    {
        Directory.CreateDirectory(destDir);
        foreach (var file in Directory.GetFiles(sourceDir))
        {
            File.Copy(file, Path.Combine(destDir, Path.GetFileName(file)), overwrite: true);
        }
        foreach (var dir in Directory.GetDirectories(sourceDir))
        {
            CopyDirectory(dir, Path.Combine(destDir, Path.GetFileName(dir)));
        }
    }

    private static void WriteUpdatedState(string itgRoot, VersionStatus status)
    {
        var statePath = Path.Combine(itgRoot, "Data", "fork_update_state.json");
        var nowIso = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ");
        var payload = new Dictionary<string, object?>
        {
            ["auto_update"] = true,
            ["installed_sha"] = status.LatestForkSha,
            ["etag"] = "",
            ["last_checked"] = nowIso,
            ["last_updated"] = nowIso,
            ["commit_message"] = status.LatestForkMessage,
            ["last_itgmania_check_date"] = DateTime.Now.ToString("yyyy-MM-dd"),
            ["itgmania_latest_version"] = status.LatestEngineVersion,
        };

        var json = JsonSerializer.Serialize(payload, new JsonSerializerOptions { WriteIndented = true }) + "\n";
        File.WriteAllText(statePath, json, new UTF8Encoding(encoderShouldEmitUTF8Identifier: false));
    }
}
