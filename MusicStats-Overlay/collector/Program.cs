using Windows.Media.Control;
using System.Diagnostics;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using Status = Windows.Media.Control.GlobalSystemMediaTransportControlsSessionPlaybackStatus;

Console.OutputEncoding = new UTF8Encoding(false);
using var host = Process.GetProcessById(int.Parse(args[0]));
string requested = args.Length > 1 ? args[1] : "";
var manager = await GlobalSystemMediaTransportControlsSessionManager.RequestAsync();
void Send(object payload) => Console.WriteLine(JsonSerializer.Serialize(payload));
string lastIds = "";
while (!host.HasExited) {
    try {
        var all = manager.GetSessions();
        var ids = all.Select(s => s.SourceAppUserModelId).Distinct().ToArray();
        var fingerprint = JsonSerializer.Serialize(ids);
        if (lastIds != fingerprint) {
            Send(new { ids });
            lastIds = fingerprint;
        }
        var candidates = all.Where(s => requested.Length > 0
            ? string.Equals(s.SourceAppUserModelId, requested, StringComparison.OrdinalIgnoreCase)
            : Regex.IsMatch(s.SourceAppUserModelId, @"yandex[. _-]*music|яндекс[. _-]*музыка|music[. _-]*yandex", RegexOptions.IgnoreCase));
        var active = candidates.OrderByDescending(s => s.GetPlaybackInfo()?.PlaybackStatus == Status.Playing).FirstOrDefault();
        if (active == null) Send(new { state="NONE" });
        else {
            var info=active.GetPlaybackInfo();
            if (info == null || info.PlaybackStatus is Status.Closed or Status.Stopped) Send(new { state="STOP" });
            else if (info.PlaybackStatus is Status.Playing or Status.Paused) {
                var m = await active.TryGetMediaPropertiesAsync();
                if (m != null && !string.IsNullOrWhiteSpace(m.Title)) {
                    var clock=active.GetTimelineProperties();
                    long? duration=clock.EndTime > clock.StartTime ? (long)(clock.EndTime-clock.StartTime).TotalMilliseconds : null;
                    long? position=clock.LastUpdatedTime.Year>1970 && clock.Position>=clock.StartTime
                        ? (long)(clock.Position-clock.StartTime).TotalMilliseconds : null;
                    bool play=info.PlaybackStatus == Status.Playing;
                    if (play && position.HasValue) {
                        var elapsed = Math.Max(0,(DateTimeOffset.UtcNow-clock.LastUpdatedTime).TotalMilliseconds);
                        position=Math.Clamp(position.Value+(long)(elapsed*(info.PlaybackRate??1.0)),0L,duration??long.MaxValue);
                    }
                    Send(new { state=play?"PLAYING":"PAUSED", title=m.Title, artist=m.Artist,
                               duration,position, app=active.SourceAppUserModelId });
                }
                else Send(new { state="WAIT" });
            }
            else Send(new { state="WAIT" });
        }
    } catch (Exception ex) { Send(new { error=ex.Message }); }
    await Task.Delay(1000);
}
