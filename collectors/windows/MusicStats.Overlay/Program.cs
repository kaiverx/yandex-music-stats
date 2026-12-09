using System.Diagnostics;
using System.Net.Http.Json;
using System.Runtime.InteropServices;
using System.Text.Json.Serialization;
using Windows.Media.Control;

internal static class Program
{
    [STAThread]
    private static void Main(string[] args)
    {
        Application.SetHighDpiMode(HighDpiMode.PerMonitorV2);
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        if (args is [] or ["--no-browser"])
        {
            DesktopRuntime.Run(openBrowser: args.Length == 0);
            return;
        }
        if (args is not [string dashboard, string appId] ||
            !Uri.TryCreate(dashboard, UriKind.Absolute, out var address) ||
            address.Scheme is not ("http" or "https") || !address.IsLoopback)
            return;

        using var mutex = new Mutex(true, @"Local\MusicStatsOverlay", out bool firstInstance);
        if (!firstInstance)
            return;

        using var widget = new TrackWidget(address, appId);
        Application.Run();
    }
}

internal sealed class TrackWidget : Form
{
    private static readonly Color Ink = Color.FromArgb(232, 247, 241);
    private static readonly Color Muted = Color.FromArgb(172, 201, 191);
    private static readonly Color Accent = Color.FromArgb(48, 96, 83);
    private readonly Label title = new() { AutoEllipsis = true, Dock = DockStyle.Fill, ForeColor = Ink, Text = "Нет активного трека" };
    private readonly Label artist = new() { AutoEllipsis = true, Dock = DockStyle.Fill, ForeColor = Muted };
    private readonly Label details = new() { Dock = DockStyle.Fill, ForeColor = Ink, Text = "Включи трек в Яндекс Музыке" };
    private readonly Button toggle;
    private readonly TableLayoutPanel layout = new() { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 4, Padding = new(12, 8, 12, 7) };
    private readonly NotifyIcon tray;
    private readonly ContextMenuStrip trayMenu = new();
    private readonly System.Windows.Forms.Timer timer = new() { Interval = 500 };
    private readonly HttpClient client;
    private readonly Uri dashboard;
    private readonly string appId;
    private GlobalSystemMediaTransportControlsSessionManager? manager;
    private (string Title, string Artist)? current;
    private long nextRead;
    private long nextRequest;
    private bool enabled = true;
    private bool expanded = true;
    private bool reading;

    internal TrackWidget(Uri dashboard, string appId, Action? importHistory = null, bool showOverlay = true)
    {
        this.dashboard = dashboard;
        this.appId = appId;
        client = new HttpClient { BaseAddress = dashboard, Timeout = TimeSpan.FromSeconds(4) };
        Text = "MusicStats";
        FormBorderStyle = FormBorderStyle.None;
        ShowInTaskbar = false;
        StartPosition = FormStartPosition.Manual;
        TopMost = true;
        BackColor = Color.FromArgb(22, 38, 34);
        ForeColor = Ink;
        Font = new Font("Segoe UI", 9);
        AutoScaleMode = AutoScaleMode.Dpi;

        var actions = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, Margin = Padding.Empty };
        actions.ColumnStyles.Add(new(SizeType.Percent, 42));
        actions.ColumnStyles.Add(new(SizeType.Percent, 58));
        toggle = ActionButton("Свернуть", () =>
        {
            expanded = !expanded;
            UpdateLayout();
            PositionWidget();
        });
        actions.Controls.Add(toggle);
        actions.Controls.Add(ActionButton("Вся статистика", OpenDashboard));
        layout.Controls.Add(actions, 0, 0);
        layout.Controls.Add(title, 0, 1);
        layout.Controls.Add(artist, 0, 2);
        layout.Controls.Add(details, 0, 3);
        Controls.Add(layout);
        UpdateLayout();

        enabled = showOverlay;
        var toggleOverlay = new ToolStripMenuItem("Виджет поверх плеера") { CheckOnClick = true, Checked = showOverlay };
        toggleOverlay.CheckedChanged += (_, _) =>
        {
            enabled = toggleOverlay.Checked;
            PositionWidget();
        };
        trayMenu.Items.Add(toggleOverlay);
        trayMenu.Items.Add("Вся статистика", null, (_, _) => OpenDashboard());
        if (importHistory is not null)
            trayMenu.Items.Add("Импорт истории JSONL…", null, (_, _) => importHistory());
        trayMenu.Items.Add("Закрыть виджет", null, (_, _) => Application.ExitThread());
        tray = new NotifyIcon { Text = "MusicStats", Icon = SystemIcons.Information, ContextMenuStrip = trayMenu, Visible = true };
        tray.DoubleClick += (_, _) => OpenDashboard();
        timer.Tick += async (_, _) => await TickAsync();
        timer.Start();
    }

    protected override bool ShowWithoutActivation => true;
    protected override CreateParams CreateParams
    {
        get
        {
            var parameters = base.CreateParams;
            const int noActivate = 0x08000000;
            parameters.ExStyle |= noActivate;
            return parameters;
        }
    }

    private static Button ActionButton(string text, Action action)
    {
        var button = new Button
        {
            Text = text, Dock = DockStyle.Fill, FlatStyle = FlatStyle.Flat,
            ForeColor = Ink, BackColor = Accent, Margin = new(0, 0, 4, 3)
        };
        button.FlatAppearance.BorderSize = 0;
        button.Click += (_, _) => action();
        return button;
    }

    private void UpdateLayout()
    {
        toggle.Text = expanded ? "Свернуть" : "Развернуть";
        title.Visible = artist.Visible = details.Visible = expanded;
        layout.RowStyles.Clear();
        layout.RowStyles.Add(new(SizeType.Absolute, Scale(37)));
        layout.RowStyles.Add(new(SizeType.Absolute, expanded ? Scale(24) : 0));
        layout.RowStyles.Add(new(SizeType.Absolute, expanded ? Scale(22) : 0));
        layout.RowStyles.Add(new(SizeType.Percent, 100));
    }

    private int Scale(int pixels) => pixels * DeviceDpi / 96;

    private bool PositionWidget()
    {
        var area = enabled ? PlayerWindow.ForegroundBounds() : Rectangle.Empty;
        if (area.Width < Scale(280) || area.Height < Scale(240))
        {
            if (Visible) Hide();
            return false;
        }

        int width = Math.Min(Scale(355), area.Width - Scale(32));
        var bounds = new Rectangle(area.Right - width - Scale(22), area.Top + Scale(66),
            width, Scale(expanded ? 149 : 54));
        if (Bounds != bounds) Bounds = bounds;
        if (!Visible) Show();
        return true;
    }

    private async Task TickAsync()
    {
        if (!PositionWidget() || !expanded || reading || Environment.TickCount64 < nextRead)
            return;

        reading = true;
        nextRead = Environment.TickCount64 + 1500;
        try
        {
            manager ??= await GlobalSystemMediaTransportControlsSessionManager.RequestAsync();
            var session = manager.GetSessions().FirstOrDefault(session =>
                string.Equals(session.SourceAppUserModelId, appId, StringComparison.OrdinalIgnoreCase));
            var media = session is null ? null : await session.TryGetMediaPropertiesAsync();
            if (IsDisposed) return;
            if (media is null || string.IsNullOrWhiteSpace(media.Title))
            {
                current = null;
                title.Text = "Нет активного трека";
                artist.Text = "";
                details.Text = "Включи трек в Яндекс Музыке";
                return;
            }

            var track = (Title: media.Title, Artist: media.Artist ?? "");
            if (track != current)
            {
                current = track;
                title.Text = track.Title;
                artist.Text = track.Artist;
                details.Text = "Загружаю статистику…";
                nextRequest = 0;
            }

            if (Environment.TickCount64 < nextRequest) return;
            nextRequest = Environment.TickCount64 + 15_000;
            var query = $"api/v1/stats/track?title={Uri.EscapeDataString(track.Title)}&artist={Uri.EscapeDataString(track.Artist)}";
            var stats = await client.GetFromJsonAsync<TrackStats>(query);
            if (!IsDisposed && stats is not null)
                details.Text = $"Прослушиваний: {stats.Listens}   ·   Полных: {stats.Complete}\nВремя: {FormatDuration(stats.ListenedMilliseconds)}";
        }
        catch (Exception ex) when (ex is HttpRequestException or TaskCanceledException or System.Text.Json.JsonException)
        {
            if (!IsDisposed) details.Text = "Статистика временно недоступна";
        }
        catch (Exception ex) when (ex is InvalidOperationException or UnauthorizedAccessException or COMException)
        {
            manager = null;
            if (!IsDisposed) details.Text = "Медиасессия временно недоступна";
        }
        finally { reading = false; }
    }

    private static string FormatDuration(long milliseconds)
    {
        long seconds = milliseconds / 1000;
        long hours = seconds / 3600;
        return hours > 0 ? $"{hours} ч {seconds / 60 % 60} мин" :
            seconds >= 60 ? $"{seconds / 60} мин {seconds % 60} с" : $"{seconds} с";
    }

    internal void OpenDashboard()
    {
        try { Process.Start(new ProcessStartInfo(dashboard.AbsoluteUri) { UseShellExecute = true }); }
        catch (System.ComponentModel.Win32Exception)
        {
            tray.ShowBalloonTip(3000, "MusicStats", "Не удалось открыть браузер.", ToolTipIcon.Warning);
        }
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            timer.Dispose();
            tray.Dispose();
            trayMenu.Dispose();
            client.Dispose();
        }
        base.Dispose(disposing);
    }

    private sealed record TrackStats(int Listens, int Complete,
        [property: JsonPropertyName("listened_ms")] long ListenedMilliseconds);
}

internal static class PlayerWindow
{
    internal static Rectangle ForegroundBounds()
    {
        var window = GetForegroundWindow();
        if (window == IntPtr.Zero || GetWindowThreadProcessId(window, out uint id) == 0)
            return Rectangle.Empty;

        try
        {
            using var process = Process.GetProcessById((int)id);
            if (process.ProcessName is not ("Яндекс Музыка" or "YandexMusic" or "Yandex Music") ||
                !GetWindowRect(window, out var bounds))
                return Rectangle.Empty;

            return Rectangle.Intersect(Screen.FromHandle(window).WorkingArea,
                Rectangle.FromLTRB(bounds.Left, bounds.Top, bounds.Right, bounds.Bottom));
        }
        catch (ArgumentException) { return Rectangle.Empty; }
        catch (InvalidOperationException) { return Rectangle.Empty; }
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Rect { public int Left, Top, Right, Bottom; }

    [DllImport("user32.dll")]
    private static extern IntPtr GetForegroundWindow();

    [DllImport("user32.dll")]
    private static extern uint GetWindowThreadProcessId(IntPtr window, out uint processId);

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GetWindowRect(IntPtr window, out Rect bounds);
}
