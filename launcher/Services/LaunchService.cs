using System.Diagnostics;
using System.IO;

namespace ITGmaniaLauncher.Services;

public sealed class LaunchService
{
    /// <summary>
    /// Starts ITGmania (with the session companion bridge when Python is available)
    /// and returns immediately so the launcher window can close cleanly.
    /// </summary>
    public void StartDetachedSession(string itgRoot)
    {
        var exePath = Path.Combine(itgRoot, "Program", "ITGmania.exe");
        if (!File.Exists(exePath))
            throw new FileNotFoundException($"ITGmania.exe was not found at '{exePath}'. Install ITGmania first.", exePath);

        var companionScript = Path.Combine(itgRoot, "Data", "itgmania_rotation_launcher.py");
        var pythonw = PathsConfig.ResolvePythonwPath();

        Process? proc;
        if (!string.IsNullOrWhiteSpace(pythonw) && File.Exists(companionScript))
        {
            proc = Process.Start(new ProcessStartInfo
            {
                FileName = pythonw,
                Arguments = $"\"{companionScript}\" --no-update --launch",
                WorkingDirectory = Path.Combine(itgRoot, "Data"),
                UseShellExecute = false,
                CreateNoWindow = true,
            });
        }
        else
        {
            proc = Process.Start(new ProcessStartInfo
            {
                FileName = exePath,
                WorkingDirectory = Path.Combine(itgRoot, "Program"),
                UseShellExecute = true,
            });
        }

        if (proc == null)
            throw new InvalidOperationException("Unable to start ITGmania.");
    }
}
