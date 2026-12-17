using System.IO;
using System.Text;
using System.Text.Json;
using Microsoft.Win32;

namespace ITGmaniaLauncher.Services;

public static class PathsConfig
{
    public const string ForkRepo = "VictorBaezM/Simply-Love-SM5";
    public const string ForkBranch = "itgmania-release";
    public const string EngineRepo = "itgmania/itgmania";

    public static readonly HashSet<string> ExcludeThemeDirs = new(StringComparer.OrdinalIgnoreCase)
    {
        ".git", ".github", "companion", "launcher"
    };

    public static readonly HashSet<string> ExcludeThemeFiles = new(StringComparer.OrdinalIgnoreCase)
    {
        ".gitignore", ".gitattributes", "install.ps1", "CUSTOM_README.md"
    };

    private static string LauncherConfigPath => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
        "ITGmaniaLauncher",
        "config.json");

    public static string ResolveItgRoot()
    {
        // 1. Check sibling / parent directory (portable placement inside ITGmania folder)
        var baseDir = AppContext.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        if (HasItgmaniaExe(baseDir)) return baseDir;

        var parent = Directory.GetParent(baseDir)?.FullName;
        if (parent != null && HasItgmaniaExe(parent)) return parent;

        // 2. Check saved launcher config (%APPDATA%\ITGmaniaLauncher\config.json)
        var saved = LoadSavedItgRoot();
        if (!string.IsNullOrWhiteSpace(saved) && HasItgmaniaExe(saved))
            return saved;

        // 3. Check Windows Uninstall Registry keys created by official ITGmania NSIS installer
        var regPath = DetectFromRegistry();
        if (!string.IsNullOrWhiteSpace(regPath) && HasItgmaniaExe(regPath))
            return regPath;

        // 4. Check common default installation directories
        foreach (var candidate in new[]
        {
            @"C:\Games\ITGmania",
            @"C:\ITGmania",
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "ITGmania"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), "ITGmania"),
        })
        {
            if (HasItgmaniaExe(candidate)) return candidate;
        }

        // Default target path if not installed yet
        return !string.IsNullOrWhiteSpace(saved) ? saved : @"C:\Games\ITGmania";
    }

    public static bool HasItgmaniaExe(string? dir)
    {
        return !string.IsNullOrWhiteSpace(dir) && File.Exists(Path.Combine(dir, "Program", "ITGmania.exe"));
    }

    public static void SaveItgRoot(string itgRoot)
    {
        try
        {
            var dir = Path.GetDirectoryName(LauncherConfigPath);
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
            var json = JsonSerializer.Serialize(
                new Dictionary<string, string> { ["itg_root"] = itgRoot },
                new JsonSerializerOptions { WriteIndented = true }) + "\n";
            File.WriteAllText(LauncherConfigPath, json, new UTF8Encoding(encoderShouldEmitUTF8Identifier: false));
        }
        catch { }
    }

    private static string? LoadSavedItgRoot()
    {
        try
        {
            if (!File.Exists(LauncherConfigPath)) return null;
            using var doc = JsonDocument.Parse(File.ReadAllText(LauncherConfigPath));
            if (doc.RootElement.TryGetProperty("itg_root", out var prop))
                return prop.GetString()?.Trim();
        }
        catch { }
        return null;
    }

    private static string? DetectFromRegistry()
    {
        var keyPaths = new[]
        {
            (Registry.LocalMachine, @"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\ITGmania"),
            (Registry.LocalMachine, @"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\ITGmania"),
            (Registry.CurrentUser, @"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\ITGmania"),
            (Registry.LocalMachine, @"SOFTWARE\ITGmania"),
            (Registry.CurrentUser, @"SOFTWARE\ITGmania"),
        };

        foreach (var (root, subKey) in keyPaths)
        {
            try
            {
                using var key = root.OpenSubKey(subKey);
                if (key == null) continue;

                var installLoc = key.GetValue("InstallLocation") as string ?? key.GetValue("") as string;
                if (!string.IsNullOrWhiteSpace(installLoc))
                {
                    var cleaned = installLoc.Trim().Trim('"');
                    if (HasItgmaniaExe(cleaned)) return cleaned;
                }

                var uninst = key.GetValue("UninstallString") as string;
                if (!string.IsNullOrWhiteSpace(uninst))
                {
                    var cleaned = uninst.Trim().Trim('"');
                    var dir = Path.GetDirectoryName(cleaned);
                    if (HasItgmaniaExe(dir)) return dir;
                }
            }
            catch { }
        }
        return null;
    }

    public static string? ResolvePythonwPath()
    {
        var preferred = new[]
        {
            @"C:\Python314\pythonw.exe",
            @"C:\Python313\pythonw.exe",
            @"C:\Python312\pythonw.exe",
            @"C:\Python311\pythonw.exe",
        };
        foreach (var path in preferred)
        {
            if (File.Exists(path)) return path;
        }

        var pathEnv = Environment.GetEnvironmentVariable("PATH") ?? string.Empty;
        foreach (var dir in pathEnv.Split(Path.PathSeparator, StringSplitOptions.RemoveEmptyEntries))
        {
            foreach (var exe in new[] { "pythonw.exe", "pyw.exe", "python.exe" })
            {
                try
                {
                    var candidate = Path.Combine(dir.Trim(), exe);
                    if (File.Exists(candidate)) return candidate;
                }
                catch { }
            }
        }

        return null;
    }
}
