using System.IO;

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

    public static string ResolveItgRoot()
    {
        var baseDir = AppContext.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        if (File.Exists(Path.Combine(baseDir, "Program", "ITGmania.exe")))
            return baseDir;

        var parent = Directory.GetParent(baseDir)?.FullName;
        if (parent != null && File.Exists(Path.Combine(parent, "Program", "ITGmania.exe")))
            return parent;

        return @"C:\Games\ITGmania";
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
