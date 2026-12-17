using System.Diagnostics;
using System.IO;

namespace ITGmaniaLauncher.Services;

public sealed class LaunchService
{
    public async Task LaunchSessionAsync(string itgRoot, IProgress<string> statusProgress)
    {
        var exePath = Path.Combine(itgRoot, "Program", "ITGmania.exe");
        if (!File.Exists(exePath))
            throw new FileNotFoundException($"ITGmania.exe was not found at '{exePath}'.", exePath);

        var companionScript = Path.Combine(itgRoot, "Data", "itgmania_rotation_launcher.py");
        var pythonw = PathsConfig.ResolvePythonwPath();

        Process? sessionProcess;
        if (!string.IsNullOrWhiteSpace(pythonw) && File.Exists(companionScript))
        {
            statusProgress.Report("Syncing rotation & launching ITGmania...");
            sessionProcess = Process.Start(new ProcessStartInfo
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
            statusProgress.Report("Launching ITGmania...");
            sessionProcess = Process.Start(new ProcessStartInfo
            {
                FileName = exePath,
                WorkingDirectory = Path.Combine(itgRoot, "Program"),
                UseShellExecute = false,
            });
        }

        if (sessionProcess == null)
            throw new InvalidOperationException("Unable to start ITGmania.");

        using (sessionProcess)
        {
            // Give ITGmania a brief moment to spawn, then stay synced until the session finishes
            await Task.Delay(1200);
            statusProgress.Report("ITGmania is running...");
            await sessionProcess.WaitForExitAsync();
        }
    }
}
