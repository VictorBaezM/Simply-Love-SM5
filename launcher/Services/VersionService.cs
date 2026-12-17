using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace ITGmaniaLauncher.Services;

public sealed class VersionStatus
{
    public string ItgRoot { get; init; } = "";
    public string InstalledEngineVersion { get; set; } = "Not installed";
    public string LatestEngineVersion { get; set; } = "";
    public string EngineInstallerUrl { get; set; } = "";
    public string EngineInstallerName { get; set; } = "";
    public bool EngineUpdateAvailable { get; set; }

    public string InstalledThemeVersion { get; set; } = "Unknown";
    public string InstalledForkSha { get; set; } = "";
    public string LatestForkSha { get; set; } = "";
    public string LatestForkMessage { get; set; } = "";
    public bool ForkUpdateAvailable { get; set; }

    public bool IsOffline { get; set; }
    public string? ErrorMessage { get; set; }

    public bool AnyUpdateAvailable => EngineUpdateAvailable || ForkUpdateAvailable;

    public string ShortInstalledSha => InstalledForkSha.Length >= 8 ? InstalledForkSha[..8] : (string.IsNullOrEmpty(InstalledForkSha) ? "unknown" : InstalledForkSha);
    public string ShortLatestSha => LatestForkSha.Length >= 8 ? LatestForkSha[..8] : LatestForkSha;
}

public sealed class VersionService
{
    private static readonly HttpClient Http = CreateHttpClient();

    private static HttpClient CreateHttpClient()
    {
        var client = new HttpClient { Timeout = TimeSpan.FromSeconds(10) };
        client.DefaultRequestHeaders.UserAgent.ParseAdd("ITGmania-Launcher/1.0");
        client.DefaultRequestHeaders.Accept.Add(new MediaTypeWithQualityHeaderValue("application/vnd.github+json"));
        return client;
    }

    public VersionStatus ReadLocalVersions(string itgRoot)
    {
        var status = new VersionStatus { ItgRoot = itgRoot };

        // 1. Read ITGmania.exe PE FileVersion
        var exePath = Path.Combine(itgRoot, "Program", "ITGmania.exe");
        if (File.Exists(exePath))
        {
            var info = FileVersionInfo.GetVersionInfo(exePath);
            var raw = !string.IsNullOrWhiteSpace(info.FileVersion)
                ? info.FileVersion.Trim()
                : $"{info.FileMajorPart}.{info.FileMinorPart}.{info.FileBuildPart}";
            status.InstalledEngineVersion = NormalizeDisplayVersion(raw);
        }

        // 2. Read Themes\Simply Love\ThemeInfo.ini
        var themeInfoPath = Path.Combine(itgRoot, "Themes", "Simply Love", "ThemeInfo.ini");
        if (File.Exists(themeInfoPath))
        {
            try
            {
                foreach (var line in File.ReadAllLines(themeInfoPath))
                {
                    var trimmed = line.Trim();
                    if (trimmed.StartsWith("Version=", StringComparison.OrdinalIgnoreCase))
                    {
                        status.InstalledThemeVersion = trimmed["Version=".Length..].Trim();
                        break;
                    }
                }
            }
            catch { }
        }

        // 3. Read Data\fork_update_state.json
        var statePath = Path.Combine(itgRoot, "Data", "fork_update_state.json");
        if (File.Exists(statePath))
        {
            try
            {
                using var doc = JsonDocument.Parse(File.ReadAllText(statePath));
                if (doc.RootElement.TryGetProperty("installed_sha", out var shaProp))
                {
                    status.InstalledForkSha = (shaProp.GetString() ?? "").Trim();
                }
            }
            catch { }
        }

        return status;
    }

    public async Task<VersionStatus> CheckForUpdatesAsync(string itgRoot, CancellationToken ct = default)
    {
        var status = ReadLocalVersions(itgRoot);

        try
        {
            var engineTask = FetchLatestEngineReleaseAsync(ct);
            var forkTask = FetchLatestForkCommitAsync(ct);
            await Task.WhenAll(engineTask, forkTask);

            var (tag, installerUrl, installerName) = await engineTask;
            if (!string.IsNullOrWhiteSpace(tag))
            {
                status.LatestEngineVersion = NormalizeDisplayVersion(tag);
                status.EngineInstallerUrl = installerUrl;
                status.EngineInstallerName = installerName;
                if (status.InstalledEngineVersion != "Not installed")
                {
                    status.EngineUpdateAvailable = CompareVersions(tag, status.InstalledEngineVersion) > 0;
                }
            }

            var (remoteSha, commitMsg) = await forkTask;
            if (!string.IsNullOrWhiteSpace(remoteSha))
            {
                status.LatestForkSha = remoteSha;
                status.LatestForkMessage = commitMsg;
                status.ForkUpdateAvailable = !string.Equals(
                    remoteSha,
                    status.InstalledForkSha,
                    StringComparison.OrdinalIgnoreCase);
            }
        }
        catch (Exception ex) when (ex is HttpRequestException or TaskCanceledException)
        {
            status.IsOffline = true;
            status.ErrorMessage = "Offline — unable to reach GitHub.";
        }
        catch (Exception ex)
        {
            status.ErrorMessage = $"Update check error: {ex.Message}";
        }

        return status;
    }

    private static async Task<(string Tag, string InstallerUrl, string InstallerName)> FetchLatestEngineReleaseAsync(CancellationToken ct)
    {
        var url = $"https://api.github.com/repos/{PathsConfig.EngineRepo}/releases/latest";
        using var resp = await Http.GetAsync(url, ct);
        resp.EnsureSuccessStatusCode();
        await using var stream = await resp.Content.ReadAsStreamAsync(ct);
        using var doc = await JsonDocument.ParseAsync(stream, cancellationToken: ct);
        var root = doc.RootElement;

        var tag = root.TryGetProperty("tag_name", out var tagEl) ? (tagEl.GetString() ?? "").Trim() : "";
        var installerUrl = "";
        var installerName = "";

        if (root.TryGetProperty("assets", out var assets) && assets.ValueKind == JsonValueKind.Array)
        {
            // Prefer the Windows-no-songs installer so existing song packs aren't duplicated
            foreach (var asset in assets.EnumerateArray())
            {
                var name = asset.TryGetProperty("name", out var nEl) ? (nEl.GetString() ?? "") : "";
                var dl = asset.TryGetProperty("browser_download_url", out var uEl) ? (uEl.GetString() ?? "") : "";
                if (name.Contains("Windows-no-songs", StringComparison.OrdinalIgnoreCase) && name.EndsWith(".exe", StringComparison.OrdinalIgnoreCase))
                {
                    installerUrl = dl;
                    installerName = name;
                    break;
                }
                if (string.IsNullOrEmpty(installerUrl) && name.Contains("Windows", StringComparison.OrdinalIgnoreCase) && name.EndsWith(".exe", StringComparison.OrdinalIgnoreCase))
                {
                    installerUrl = dl;
                    installerName = name;
                }
            }
        }

        return (tag, installerUrl, installerName);
    }

    private static async Task<(string Sha, string Message)> FetchLatestForkCommitAsync(CancellationToken ct)
    {
        var url = $"https://api.github.com/repos/{PathsConfig.ForkRepo}/commits/{PathsConfig.ForkBranch}";
        using var resp = await Http.GetAsync(url, ct);
        resp.EnsureSuccessStatusCode();
        await using var stream = await resp.Content.ReadAsStreamAsync(ct);
        using var doc = await JsonDocument.ParseAsync(stream, cancellationToken: ct);
        var root = doc.RootElement;

        var sha = root.TryGetProperty("sha", out var shaEl) ? (shaEl.GetString() ?? "").Trim() : "";
        var msg = "";
        if (root.TryGetProperty("commit", out var commitEl) && commitEl.TryGetProperty("message", out var msgEl))
        {
            msg = (msgEl.GetString() ?? "").Split('\n')[0].Trim();
        }

        return (sha, msg);
    }

    private static string NormalizeDisplayVersion(string raw)
    {
        var clean = raw.Trim();
        if (clean.StartsWith("v", StringComparison.OrdinalIgnoreCase))
            clean = clean[1..];
        return "v" + clean;
    }

    public static int CompareVersions(string a, string b)
    {
        var pa = ParseParts(a);
        var pb = ParseParts(b);
        var len = Math.Max(pa.Length, pb.Length);
        for (int i = 0; i < len; i++)
        {
            var va = i < pa.Length ? pa[i] : 0;
            var vb = i < pb.Length ? pb[i] : 0;
            if (va != vb) return va.CompareTo(vb);
        }
        return 0;
    }

    private static int[] ParseParts(string s)
    {
        return Regex.Matches(s ?? "", @"\d+")
            .Select(m => int.TryParse(m.Value, out var n) ? n : 0)
            .Take(4)
            .ToArray();
    }
}
