using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Interop;
using System.Windows.Media;
using ITGmaniaLauncher.Services;

namespace ITGmaniaLauncher;

public partial class MainWindow : Window
{
    private readonly VersionService _versionService = new();
    private readonly UpdateService _updateService = new();
    private readonly LaunchService _launchService = new();
    private readonly string _itgRoot;

    private VersionStatus _currentStatus = new();
    private bool _isBusy;

    private static readonly SolidColorBrush BadgeUpToDateBg = new(Color.FromRgb(0x10, 0x2B, 0x22));
    private static readonly SolidColorBrush BadgeUpToDateFg = new(Color.FromRgb(0x34, 0xD3, 0x99));
    private static readonly SolidColorBrush BadgeUpdateBg = new(Color.FromRgb(0x33, 0x24, 0x0C));
    private static readonly SolidColorBrush BadgeUpdateFg = new(Color.FromRgb(0xFB, 0xBF, 0x24));
    private static readonly SolidColorBrush BadgeNeutralBg = new(Color.FromRgb(0x1E, 0x29, 0x3B));
    private static readonly SolidColorBrush BadgeNeutralFg = new(Color.FromRgb(0x94, 0xA3, 0xB8));

    [DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int attrValue, int attrSize);

    public MainWindow()
    {
        InitializeComponent();
        _itgRoot = PathsConfig.ResolveItgRoot();
        SubtitleText.Text = $"Simply Love Custom Fork  ·  {_itgRoot}";
        SourceInitialized += (_, _) => EnableDarkTitleBar();
        Loaded += async (_, _) => await RefreshVersionsAsync();
    }

    private void EnableDarkTitleBar()
    {
        try
        {
            var hwnd = new WindowInteropHelper(this).Handle;
            if (hwnd == IntPtr.Zero) return;
            int enabled = 1;
            // DWMWA_USE_IMMERSIVE_DARK_MODE (20 on Win11 / newer Win10, 19 on older Win10)
            if (DwmSetWindowAttribute(hwnd, 20, ref enabled, sizeof(int)) != 0)
            {
                DwmSetWindowAttribute(hwnd, 19, ref enabled, sizeof(int));
            }
        }
        catch { }
    }

    private void SetBusy(bool busy, bool showProgress = false)
    {
        _isBusy = busy;
        CheckButton.IsEnabled = !busy;
        PlayButton.IsEnabled = !busy;
        UpdateButton.IsEnabled = !busy;
        UpdateProgressBar.Visibility = showProgress ? Visibility.Visible : Visibility.Collapsed;
        if (!showProgress)
        {
            UpdateProgressBar.IsIndeterminate = false;
            UpdateProgressBar.Value = 0;
        }
    }

    private void ApplyLocalVersionsToUi(VersionStatus st)
    {
        EngineInstalledText.Text = $"Installed: {st.InstalledEngineVersion}";
        ForkInstalledText.Text = $"Installed: v{st.InstalledThemeVersion}  ·  commit {st.ShortInstalledSha}";
    }

    private void ApplyRemoteVersionsToUi(VersionStatus st)
    {
        ApplyLocalVersionsToUi(st);

        if (st.IsOffline)
        {
            SetBadge(EngineBadge, EngineBadgeText, "Offline", BadgeNeutralBg, BadgeNeutralFg);
            SetBadge(ForkBadge, ForkBadgeText, "Offline", BadgeNeutralBg, BadgeNeutralFg);
            UpdateButton.Visibility = Visibility.Collapsed;
            StatusText.Text = "Offline — ready to launch local installation.";
            return;
        }

        if (!string.IsNullOrEmpty(st.ErrorMessage))
        {
            SetBadge(EngineBadge, EngineBadgeText, "Check failed", BadgeNeutralBg, BadgeNeutralFg);
            SetBadge(ForkBadge, ForkBadgeText, "Check failed", BadgeNeutralBg, BadgeNeutralFg);
            UpdateButton.Visibility = Visibility.Collapsed;
            StatusText.Text = st.ErrorMessage;
            return;
        }

        // Engine badge
        if (st.EngineUpdateAvailable)
        {
            SetBadge(EngineBadge, EngineBadgeText, $"{st.LatestEngineVersion} available", BadgeUpdateBg, BadgeUpdateFg);
        }
        else if (!string.IsNullOrEmpty(st.LatestEngineVersion))
        {
            SetBadge(EngineBadge, EngineBadgeText, "Up to date", BadgeUpToDateBg, BadgeUpToDateFg);
        }
        else
        {
            SetBadge(EngineBadge, EngineBadgeText, "Unknown", BadgeNeutralBg, BadgeNeutralFg);
        }

        // Fork badge
        if (st.ForkUpdateAvailable)
        {
            SetBadge(ForkBadge, ForkBadgeText, $"Update ({st.ShortLatestSha})", BadgeUpdateBg, BadgeUpdateFg);
        }
        else if (!string.IsNullOrEmpty(st.LatestForkSha))
        {
            SetBadge(ForkBadge, ForkBadgeText, "Up to date", BadgeUpToDateBg, BadgeUpToDateFg);
        }
        else
        {
            SetBadge(ForkBadge, ForkBadgeText, "Unknown", BadgeNeutralBg, BadgeNeutralFg);
        }

        // Conditional Update button: ONLY visible when an update is actually found
        if (st.AnyUpdateAvailable)
        {
            UpdateButton.Visibility = Visibility.Visible;
            if (st.EngineUpdateAvailable && st.ForkUpdateAvailable)
            {
                UpdateButton.Content = "Install Updates";
                StatusText.Text = $"Updates available: ITGmania {st.LatestEngineVersion} and fork {st.ShortLatestSha}.";
            }
            else if (st.EngineUpdateAvailable)
            {
                UpdateButton.Content = $"Update ITGmania ({st.LatestEngineVersion})";
                StatusText.Text = $"ITGmania {st.LatestEngineVersion} is available from GitHub Releases.";
            }
            else
            {
                UpdateButton.Content = "Install Update";
                StatusText.Text = $"New fork update ({st.ShortLatestSha}): {st.LatestForkMessage}";
            }
        }
        else
        {
            UpdateButton.Visibility = Visibility.Collapsed;
            StatusText.Text = "Everything is up to date. Ready to play.";
        }
    }

    private static void SetBadge(System.Windows.Controls.Border border, System.Windows.Controls.TextBlock text, string label, Brush bg, Brush fg)
    {
        border.Background = bg;
        text.Foreground = fg;
        text.Text = label;
    }

    private async Task RefreshVersionsAsync()
    {
        if (_isBusy) return;

        // Populate local versions immediately so UI feels instant
        _currentStatus = _versionService.ReadLocalVersions(_itgRoot);
        ApplyLocalVersionsToUi(_currentStatus);
        SetBadge(EngineBadge, EngineBadgeText, "Checking...", BadgeNeutralBg, BadgeNeutralFg);
        SetBadge(ForkBadge, ForkBadgeText, "Checking...", BadgeNeutralBg, BadgeNeutralFg);
        UpdateButton.Visibility = Visibility.Collapsed;
        StatusText.Text = "Checking GitHub for updates...";
        CheckButton.IsEnabled = false;

        try
        {
            _currentStatus = await _versionService.CheckForUpdatesAsync(_itgRoot);
            ApplyRemoteVersionsToUi(_currentStatus);
        }
        finally
        {
            if (!_isBusy)
            {
                CheckButton.IsEnabled = true;
            }
        }
    }

    private async void CheckButton_Click(object sender, RoutedEventArgs e)
    {
        await RefreshVersionsAsync();
    }

    private async void UpdateButton_Click(object sender, RoutedEventArgs e)
    {
        if (_isBusy || !_currentStatus.AnyUpdateAvailable) return;

        SetBusy(true, showProgress: true);
        var progress = new Progress<UpdateProgress>(p =>
        {
            StatusText.Text = p.Message;
            UpdateProgressBar.IsIndeterminate = p.IsIndeterminate;
            if (!p.IsIndeterminate)
            {
                UpdateProgressBar.Value = p.Percent;
            }
        });

        try
        {
            await _updateService.InstallUpdatesAsync(_currentStatus, progress);
            SetBusy(false, showProgress: false);
            await RefreshVersionsAsync();
        }
        catch (Exception ex)
        {
            SetBusy(false, showProgress: false);
            StatusText.Text = $"Update failed: {ex.Message}";
            MessageBox.Show(this, ex.Message, "Update Failed", MessageBoxButton.OK, MessageBoxImage.Warning);
        }
    }

    private async void PlayButton_Click(object sender, RoutedEventArgs e)
    {
        if (_isBusy) return;

        SetBusy(true, showProgress: false);
        var statusProgress = new Progress<string>(msg =>
        {
            StatusText.Text = msg;
            if (msg.Contains("running", StringComparison.OrdinalIgnoreCase) && WindowState == WindowState.Normal)
            {
                WindowState = WindowState.Minimized;
            }
        });

        try
        {
            await _launchService.LaunchSessionAsync(_itgRoot, statusProgress);
        }
        catch (Exception ex)
        {
            MessageBox.Show(this, ex.Message, "Launch Error", MessageBoxButton.OK, MessageBoxImage.Error);
        }
        finally
        {
            SetBusy(false, showProgress: false);
            if (WindowState == WindowState.Minimized)
            {
                WindowState = WindowState.Normal;
            }
            StatusText.Text = _currentStatus.AnyUpdateAvailable
                ? "ITGmania closed. Updates are available."
                : "Ready to play.";
        }
    }
}
