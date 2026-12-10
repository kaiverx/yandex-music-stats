using System.Diagnostics;
using System.Net.Http;
using System.Net.Http.Json;
using System.Runtime.InteropServices;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;
using Windows.Media.Control;

internal sealed class TrackWidget : IDisposable
{
    private readonly OverlaySurface surface = new();
    private readonly NotifyIcon tray;
    private readonly ContextMenuStrip trayMenu = new();
    private readonly System.Windows.Forms.Timer timer = new() { Interval = 500 };
    private readonly HttpClient client;
    private readonly Uri dashboard;
    private readonly string appId;
    private readonly ListeningSession listening = new();
    private GlobalSystemMediaTransportControlsSessionManager? manager;
    private (string Title, string Artist)? currentTrack;
    private TrackStats? trackStats;
    private string? currentArtist;
    private ArtistStats? artistStats;
    private long nextTrackRequest;
    private long nextArtistRequest;
    private long nextChartRequest;
    private long nextRowsRead;
    private Dictionary<string, ChartEntry> chartByTrack = new(StringComparer.Ordinal);
    private Dictionary<string, ChartEntry> chartByRow = new(StringComparer.Ordinal);
    private Task<ArtistTrackRow[]>? rowsRead;
    private (IntPtr Handle, Rectangle Area, int Dpi, string Title) rowsFor;
    private ArtistTrackRow[] rows = [];
    private bool enabled;
    private bool reading;
    private bool disposed;

    internal TrackWidget(Uri dashboard, string appId, Action? importHistory = null, bool showOverlay = true)
    {
        this.dashboard = dashboard;
        this.appId = appId;
        client = new HttpClient(new HttpClientHandler { UseProxy = false })
        { BaseAddress = dashboard, Timeout = TimeSpan.FromSeconds(4) };
        enabled = showOverlay;
        var toggleOverlay = new ToolStripMenuItem("Статистика поверх плеера") { CheckOnClick = true, Checked = enabled };
        toggleOverlay.CheckedChanged += (_, _) =>
        {
            enabled = toggleOverlay.Checked;
            if (!enabled) surface.Hide();
        };
        trayMenu.Items.Add(toggleOverlay);
        trayMenu.Items.Add("Вся статистика", null, (_, _) => OpenDashboard());
        if (importHistory is not null)
            trayMenu.Items.Add("Импорт истории JSONL…", null, (_, _) => importHistory());
        trayMenu.Items.Add("Выйти из MusicStats", null, (_, _) => Application.ExitThread());
        tray = new NotifyIcon { Text = "MusicStats", Icon = SystemIcons.Information, ContextMenuStrip = trayMenu, Visible = true };
        tray.DoubleClick += (_, _) => OpenDashboard();
        timer.Tick += async (_, _) => await TickAsync();
        timer.Start();
    }

    private async Task TickAsync()
    {
        var foreground = enabled ? PlayerWindow.Foreground() : default;
        if (foreground.Handle == IntPtr.Zero) surface.Hide();
        if (reading || disposed) return;

        reading = true;
        try
        {
            var now = Environment.TickCount64;
            await ReadPlayback(now, foreground.Handle != IntPtr.Zero);
            if (disposed || foreground.Handle == IntPtr.Zero) return;
            var layout = PlayerLayout.For(foreground.Area, foreground.Dpi, foreground.Title);
            if (now >= nextChartRequest)
            {
                nextChartRequest = now + 15_000;
                var chart = await GetStats<ChartEntry[]>("api/v1/stats/chart");
                if (chart is not null)
                {
                    chartByTrack = UniqueKeys(chart, entry => TrackIdentity(entry.Title, entry.Artist));
                    chartByRow = UniqueKeys(chart, entry => NormalizeCredit($"{entry.Artist} {entry.Title}"));
                }
            }

            if (layout.ArtistName != currentArtist)
            {
                currentArtist = layout.ArtistName;
                artistStats = null;
                nextArtistRequest = 0;
            }
            if (currentArtist is not null && !layout.Artist.IsEmpty && now >= nextArtistRequest)
            {
                nextArtistRequest = now + 15_000;
                artistStats = await GetStats<ArtistStats>($"api/v1/stats/artist?artist={Uri.EscapeDataString(currentArtist)}");
            }
            if (disposed || !enabled || PlayerWindow.Foreground() != foreground) return;

            string track = trackStats is { } stats
                ? $"{stats.Listens} просл.  ·  {Duration(stats.ListenedMilliseconds)}" : "";
            string session = $"Сессия: {Duration(listening.Milliseconds)}";
            string artist = artistStats is { } history && currentArtist is not null
                ? history.Rank is int rank
                    ? $"Личный топ №{rank}  ·  {Duration(history.ListenedMilliseconds)}"
                    : "В твоей истории пока 0 с"
                : "";
            var captions = new List<OverlaySurface.Caption>
            {
                new(layout.Track, track, Center: true),
                new(layout.Session, session), new(layout.Artist, artist)
            };
            if (currentTrack is { } playing &&
                chartByTrack.TryGetValue(TrackIdentity(playing.Title, playing.Artist), out var active))
                captions.Add(new(layout.TrackRank, $"7 дней: {RankLabel(active)}", Center: true, Ink: MovementColor(active)));

            if (layout.ArtistName is not null && chartByRow.Count > 0)
                AddArtistRows(foreground, now, captions);

            var visible = Rectangle.Intersect(foreground.Area, Screen.FromHandle(foreground.Handle).WorkingArea);
            surface.Present(visible, foreground.Dpi, captions.Where(caption => visible.Contains(caption.Area)).ToArray());
        }
        finally { reading = false; }
    }

    private void AddArtistRows((IntPtr Handle, Rectangle Area, int Dpi, string Title) foreground,
                               long now, List<OverlaySurface.Caption> captions)
    {
        if (rowsRead?.IsCompleted == true)
        {
            rows = rowsFor == foreground && rowsRead.IsCompletedSuccessfully ? rowsRead.Result : [];
            rowsRead = null;
        }
        if (rowsFor != foreground) rows = [];
        if (rowsRead is null && (rowsFor != foreground || now >= nextRowsRead))
        {
            rowsFor = foreground;
            nextRowsRead = now + 4_000;
            rowsRead = Task.Run(() => ArtistTrackRows.Read(foreground.Area, foreground.Dpi));
        }
        if (rows.Length == 0) return;
        using var font = new Font("Segoe UI", 14 * foreground.Dpi / 96f, FontStyle.Bold, GraphicsUnit.Pixel);
        foreach (var row in rows)
        {
            if (chartByRow.TryGetValue(NormalizeCredit(row.AccessibleName), out var match) &&
                TextRenderer.MeasureText(match.Title, font).Width <= row.TitleSpace)
                captions.Add(new(row.Area, $"{RankLabel(match, compact: true)} · {match.Count}× · {ClockDuration(match.ListenedMilliseconds)}",
                    Ink: MovementColor(match)));
        }
    }

    private static Dictionary<string, ChartEntry> UniqueKeys(ChartEntry[] chart, Func<ChartEntry, string> key) =>
        chart.GroupBy(key, StringComparer.Ordinal).Where(group => group.Count() == 1)
            .ToDictionary(group => group.Key, group => group.Single(), StringComparer.Ordinal);

    private static string NormalizeCredit(string text) => Regex.Replace(text.Trim().Normalize(), @"\s+", " ").ToUpperInvariant();

    private static string TrackIdentity(string title, string? artist)
    {
        var credits = Regex.Split(artist ?? "", @"[,;]|\s+(?:feat(?:uring)?|ft)\.?\s+", RegexOptions.IgnoreCase)
            .Select(NormalizeCredit).Where(credit => credit.Length > 0).Distinct().Order(StringComparer.Ordinal);
        return NormalizeCredit(title) + "\n" + string.Join("\n", credits);
    }

    private static string RankLabel(ChartEntry entry, bool compact = false) => entry.Rank is int rank
        ? $"№{rank}" + (entry.Change switch
        {
            > 0 => $" ↑{entry.Change}",
            < 0 => $" ↓{-entry.Change}",
            null => compact ? " нов." : " новый",
            _ => " —"
        })
        : compact ? "вне топа" : $"вне топа (был №{entry.PreviousRank})";

    private static string ClockDuration(long milliseconds)
    {
        long seconds = milliseconds / 1000;
        return seconds >= 3600 ? $"{seconds / 3600}:{seconds / 60 % 60:00}:{seconds % 60:00}" :
            $"{seconds / 60}:{seconds % 60:00}";
    }

    private static Color? MovementColor(ChartEntry entry) => entry.Change switch
    {
        > 0 => Color.FromArgb(153, 249, 183),
        < 0 => Color.FromArgb(255, 171, 168),
        _ => null
    };

    private async Task ReadPlayback(long now, bool visible)
    {
        try
        {
            manager ??= await GlobalSystemMediaTransportControlsSessionManager.RequestAsync();
            var session = manager.GetSessions().FirstOrDefault(session =>
                string.Equals(session.SourceAppUserModelId, appId, StringComparison.OrdinalIgnoreCase));
            listening.Observe(now, session?.GetPlaybackInfo().PlaybackStatus ==
                GlobalSystemMediaTransportControlsSessionPlaybackStatus.Playing);
            if (!visible || disposed) return;

            var media = session is null ? null : await session.TryGetMediaPropertiesAsync();
            if (disposed) return;
            if (media is null || string.IsNullOrWhiteSpace(media.Title))
            {
                currentTrack = null;
                trackStats = null;
                return;
            }
            var track = (Title: media.Title, Artist: media.Artist ?? "");
            if (track != currentTrack)
            {
                currentTrack = track;
                trackStats = null;
                nextTrackRequest = 0;
            }
            if (now < nextTrackRequest) return;
            nextTrackRequest = now + 15_000;
            trackStats = await GetStats<TrackStats>(
                $"api/v1/stats/track?title={Uri.EscapeDataString(track.Title)}&artist={Uri.EscapeDataString(track.Artist)}");
        }
        catch (Exception error) when (error is InvalidOperationException or UnauthorizedAccessException or COMException)
        {
            manager = null;
            listening.Observe(now, false);
        }
    }

    private async Task<T?> GetStats<T>(string query)
    {
        try { return await client.GetFromJsonAsync<T>(query); }
        catch (Exception error) when (error is HttpRequestException or TaskCanceledException or JsonException or ObjectDisposedException)
        { return default; }
    }

    private static string Duration(long milliseconds)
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

    public void Dispose()
    {
        disposed = true;
        timer.Dispose();
        tray.Dispose();
        trayMenu.Dispose();
        client.Dispose();
        surface.Dispose();
    }

    private sealed record TrackStats(int Listens,
        [property: JsonPropertyName("listened_ms")] long ListenedMilliseconds);
    private sealed record ArtistStats(int? Rank,
        [property: JsonPropertyName("listened_ms")] long ListenedMilliseconds);
    private sealed record ChartEntry(string Title, string? Artist, int? Rank, int? Change, int Count,
        [property: JsonPropertyName("previous_rank")] int? PreviousRank,
        [property: JsonPropertyName("listened_ms")] long ListenedMilliseconds);
}

internal sealed class ListeningSession
{
    private const long Idle = 30 * 60 * 1000;
    private long lastSample;
    private long lastPlaying;
    private bool wasPlaying;
    internal long Milliseconds { get; private set; }

    internal void Observe(long now, bool playing)
    {
        long interval = now - lastSample;
        if (now - lastPlaying >= Idle) Milliseconds = 0;
        else if (wasPlaying && playing && interval is > 0 and <= 5000) Milliseconds += interval;
        if (playing) lastPlaying = now;
        wasPlaying = playing;
        lastSample = now;
    }
}
