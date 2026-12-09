using System.Net.Http.Json;
using System.Text;
using System.Text.Json;
using Microsoft.Data.Sqlite;
using Windows.Media.Control;
using Session = Windows.Media.Control.GlobalSystemMediaTransportControlsSession;

if (args is ["--list"]) {
    var manager = await GlobalSystemMediaTransportControlsSessionManager.RequestAsync();
    foreach (var s in manager.GetSessions()) {
        var media = await s.TryGetMediaPropertiesAsync();
        var time = s.GetTimelineProperties();
        Console.WriteLine($"{s.SourceAppUserModelId} | {media.Artist} — {media.Title} | {s.GetPlaybackInfo().PlaybackStatus} | {time.Position} / {time.EndTime}");
    }
    return;
}
if (args.Length != 2 || args[0] != "--app-id" || string.IsNullOrWhiteSpace(args[1])) {
    Console.Error.WriteLine("Use --list, then --app-id <exact SourceAppUserModelId>.");
    Environment.ExitCode = 2;
    return;
}
using var stop = new CancellationTokenSource();
Console.CancelKeyPress += (_, e) => { e.Cancel = true; stop.Cancel(); };
var server = Environment.GetEnvironmentVariable("MUSICSTATS_SERVER") ?? "http://127.0.0.1:8000";
await WindowsCollector.CaptureAsync(args[1], server,
    Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "MusicStats"), stop.Token);

public static class WindowsCollector
{
    public static async Task CaptureAsync(string appId, string server, string folder, CancellationToken stop)
    {
        Directory.CreateDirectory(folder);
        using var lease = File.Open(Path.Combine(folder, "collector.lock"), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
        var manager = await GlobalSystemMediaTransportControlsSessionManager.RequestAsync();
        var database = new SqliteConnectionStringBuilder { DataSource = Path.Combine(folder, "events.sqlite3") }.ToString();
        using var journal = new Journal(database);
        var sender = journal.UploadAsync(server, stop);
        Console.WriteLine($"Collecting {appId} | {folder} | Ctrl+C to exit");
        while (!stop.IsCancellationRequested) {
            try {
                var s = manager.GetSessions().FirstOrDefault(s => string.Equals(s.SourceAppUserModelId, appId, StringComparison.OrdinalIgnoreCase));
                if (s == null) journal.Observe(null);
                else {
                    var playback = s.GetPlaybackInfo().PlaybackStatus;
                    if (playback == GlobalSystemMediaTransportControlsSessionPlaybackStatus.Stopped ||
                        playback == GlobalSystemMediaTransportControlsSessionPlaybackStatus.Closed) journal.Observe(null);
                    else if (playback is GlobalSystemMediaTransportControlsSessionPlaybackStatus.Playing or GlobalSystemMediaTransportControlsSessionPlaybackStatus.Paused) {
                        var metadata = await s.TryGetMediaPropertiesAsync();
                        if (!string.IsNullOrWhiteSpace(metadata.Title)) {
                            var clock = s.GetTimelineProperties();
                            long? duration = clock.EndTime > clock.StartTime ? (long)(clock.EndTime - clock.StartTime).TotalMilliseconds : null;
                            long? pos = clock.LastUpdatedTime.Year > 1970 && clock.Position >= clock.StartTime
                                ? (long)(clock.Position - clock.StartTime).TotalMilliseconds : null;
                            var playing = playback == GlobalSystemMediaTransportControlsSessionPlaybackStatus.Playing;
                            if (playing && pos.HasValue) {
                                var elapsed = Math.Max(0, (DateTimeOffset.UtcNow - clock.LastUpdatedTime).TotalMilliseconds);
                                var speed = s.GetPlaybackInfo().PlaybackRate ?? 1.0;
                                pos = Math.Clamp(pos.Value + (long)(elapsed * speed), 0L, duration ?? long.MaxValue);
                            }
                            journal.Observe(new Sample(metadata.Title, metadata.Artist, pos, duration, playing ? "PLAYING" : "PAUSED", DateTimeOffset.UtcNow));
                        }
                    }
                }
            } catch (Exception ex) { Console.Error.WriteLine("Collection: " + ex.Message); }
            try { await Task.Delay(1000, stop); } catch (OperationCanceledException) { break; }
        }
        await sender;
    }
}

record Sample(string Title, string Artist, long? Position, long? Duration, string State, DateTimeOffset At);

sealed class Journal : IDisposable {
    readonly string database;
    readonly SqliteConnection writer;
    readonly string device;
    public Journal(string database) {
        this.database = database;
        writer = new SqliteConnection(database);
        writer.Open();
        using var setup = writer.CreateCommand();
        setup.CommandText = """
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS uploads(endpoint TEXT PRIMARY KEY, seq INTEGER NOT NULL);
            INSERT OR IGNORE INTO meta VALUES('device',$device);
            """;
        setup.Parameters.AddWithValue("$device", "windows-" + Guid.NewGuid());
        setup.ExecuteNonQuery();
        setup.CommandText = "SELECT v FROM meta WHERE k='device'";
        device = (string)setup.ExecuteScalar()!;
    }
    public void Observe(Sample? current) {
        using var tx = writer.BeginTransaction();
        using var cmd = writer.CreateCommand();
        cmd.Transaction = tx;
        cmd.CommandText = "SELECT v FROM meta WHERE k='snapshot'";
        var previous = cmd.ExecuteScalar() is string json ? JsonSerializer.Deserialize<Sample>(json) : null;
        bool same = previous != null && current != null && previous.Title == current.Title && previous.Artist == current.Artist;
        var now = current?.At ?? DateTimeOffset.UtcNow;
        void Event(string type, Sample s) {
            var body = JsonSerializer.Serialize(new {
                event_id = Guid.NewGuid().ToString(), device_id = device, source = "yandex_music", event_type = type,
                track_id = (string?)null, title = s.Title, artist = s.Artist, position_ms = s.Position, duration_ms = s.Duration,
                playback_state = s.State, occurred_at = s.At.ToString("yyyy-MM-dd'T'HH:mm:ss.fff'Z'")
            });
            cmd.CommandText = "INSERT INTO events(body) VALUES($body)";
            cmd.Parameters.Clear(); cmd.Parameters.AddWithValue("$body", body); cmd.ExecuteNonQuery();
            Console.WriteLine($"{type} | {s.Artist} — {s.Title}");
        }
        if (previous != null && !same) {
            var nearEnd = previous.Position is long p && previous.Duration is long d && d >= 5000 && p >= d - 1500;
            Event(nearEnd ? "TRACK_ENDED" : current == null ? "PLAYBACK_STOPPED" : "TRACK_CHANGED",
                previous with { At = now - previous.At > TimeSpan.FromSeconds(10) ? previous.At : now, State = "STOPPED" });
        }
        if (current != null) {
            if (!same && current.State == "PLAYING") Event("TRACK_STARTED", current);
            else if (!same) current = null;
            else if (current.State != previous!.State) Event(current.State == "PLAYING" ? "PLAYBACK_RESUMED" : "PLAYBACK_PAUSED", current);
        }
        cmd.Parameters.Clear();
        cmd.CommandText = current == null ? "DELETE FROM meta WHERE k='snapshot'" : "INSERT OR REPLACE INTO meta VALUES('snapshot',$v)";
        if (current != null) cmd.Parameters.AddWithValue("$v", JsonSerializer.Serialize(current));
        cmd.ExecuteNonQuery(); tx.Commit();
    }
    public async Task UploadAsync(string server, CancellationToken token) {
        using var connection = new SqliteConnection(database);
        connection.Open();
        using var http = new HttpClient { Timeout = TimeSpan.FromSeconds(8) };
        server = server.TrimEnd('/');
        while (!token.IsCancellationRequested) {
            try {
                using var cmd = connection.CreateCommand();
                cmd.CommandText = "SELECT seq,body FROM events WHERE seq>COALESCE((SELECT seq FROM uploads WHERE endpoint=$url),0) ORDER BY seq LIMIT 1";
                cmd.Parameters.AddWithValue("$url", server);
                long seq = 0;
                string? body = null;
                using (var reader = cmd.ExecuteReader()) {
                    if (reader.Read()) { seq = reader.GetInt64(0); body = reader.GetString(1); }
                }
                if (body != null) {
                    using var content = new StringContent(body, Encoding.UTF8, "application/json");
                    using var response = await http.PostAsync(server + "/api/v1/events", content, token);
                    response.EnsureSuccessStatusCode();
                    var ack = await response.Content.ReadFromJsonAsync<JsonElement>(cancellationToken: token);
                    using var original = JsonDocument.Parse(body);
                    if (ack.GetProperty("event_id").GetString() != original.RootElement.GetProperty("event_id").GetString()
                        || ack.GetProperty("status").GetString() is not ("saved" or "duplicate")) throw new IOException("Invalid acknowledgement");
                    cmd.CommandText = "INSERT INTO uploads VALUES($url,$seq) ON CONFLICT(endpoint) DO UPDATE SET seq=max(seq,excluded.seq)";
                    cmd.Parameters.AddWithValue("$seq", seq); cmd.ExecuteNonQuery();
                    continue;
                }
            } catch (Exception ex) when (!token.IsCancellationRequested) { Console.Error.WriteLine("Upload: " + ex.Message); }
            catch (OperationCanceledException) { break; }
            try { await Task.Delay(5000, token); } catch (OperationCanceledException) { break; }
        }
    }
    public void Dispose() => writer.Dispose();
}
