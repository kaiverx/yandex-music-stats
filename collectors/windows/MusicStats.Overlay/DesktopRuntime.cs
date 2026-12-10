using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Net.Http.Json;
using System.Text.Json;

internal static class DesktopRuntime
{
    private const string YandexMusic = "ru.yandex.desktop.music";

    internal static void Run(bool openBrowser)
    {
        var folder = Environment.GetEnvironmentVariable("MUSICSTATS_DATA_DIR") ??
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "MusicStats");
        var database = Path.Combine(folder, "library.sqlite3");
        var servicePath = Path.Combine(AppContext.BaseDirectory, "service", "python.exe");
        var port = int.TryParse(Environment.GetEnvironmentVariable("MUSICSTATS_DESKTOP_PORT"), out int configured)
            && configured is >= 1024 and <= 65535 ? configured : 18081;
        var address = new Uri($"http://127.0.0.1:{port}/");
        using var mutex = new Mutex(true, $"Local\\MusicStatsDesktop-{port}", out bool owner);
        if (!owner)
        {
            if (openBrowser)
                Process.Start(new ProcessStartInfo(address.AbsoluteUri) { UseShellExecute = true });
            return;
        }

        using var stop = new CancellationTokenSource();
        Process? service = null;
        Task? collector = null;
        try
        {
            Directory.CreateDirectory(folder);
            service = StartService(servicePath, database, "--port", port.ToString(), "--parent", Environment.ProcessId.ToString());
            WaitUntilReady(service, address);

            using var self = Process.GetCurrentProcess();
            bool legacyRunning = false;
            foreach (var legacy in Process.GetProcessesByName("MusicStats.Windows"))
            {
                using (legacy)
                    legacyRunning |= legacy.SessionId == self.SessionId;
            }
            if (!legacyRunning)
                collector = Task.Run(async () =>
                {
                    try { await WindowsCollector.CaptureAsync(YandexMusic, address.AbsoluteUri, folder, stop.Token); }
                    catch (Exception error) { File.AppendAllText(Path.Combine(folder, "desktop.log"), error + Environment.NewLine); }
                });
            using var widget = new TrackWidget(address, YandexMusic, () => ImportHistory(servicePath, database),
                showOverlay: !legacyRunning);
            if (openBrowser)
            {
                if (legacyRunning)
                    MessageBox.Show("Старый сборщик MusicStats уже запущен. Для сбора в новой версии закрой старый батник и перезапусти приложение.",
                        "MusicStats", MessageBoxButtons.OK, MessageBoxIcon.Information);
                widget.OpenDashboard();
            }
            Application.Run();
        }
        catch (Exception error)
        {
            try { File.AppendAllText(Path.Combine(folder, "desktop.log"), error + Environment.NewLine); }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
            if (openBrowser)
                MessageBox.Show($"MusicStats не запустился. Подробности в файле {Path.Combine(folder, "desktop.log")}.",
                    "MusicStats", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
        finally
        {
            stop.Cancel();
            if (collector is not null)
                try { collector.Wait(TimeSpan.FromSeconds(2)); }
                catch (AggregateException) { }
            if (service is not null)
            {
                if (!service.HasExited) service.Kill();
                service.Dispose();
            }
        }
    }

    private static Process StartService(string path, string database, params string[] arguments)
    {
        var start = new ProcessStartInfo(path)
        {
            UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = System.Text.Encoding.UTF8,
            StandardErrorEncoding = System.Text.Encoding.UTF8
        };
        start.ArgumentList.Add("-B");
        start.ArgumentList.Add("-X");
        start.ArgumentList.Add("utf8");
        start.ArgumentList.Add(Path.Combine(Path.GetDirectoryName(path)!, "musicstats_desktop.py"));
        start.ArgumentList.Add("--db");
        start.ArgumentList.Add(database);
        foreach (var argument in arguments) start.ArgumentList.Add(argument);
        return Process.Start(start) ?? throw new InvalidOperationException("Failed to start the local service.");
    }

    private static void WaitUntilReady(Process service, Uri address)
    {
        using var client = new HttpClient(new HttpClientHandler { UseProxy = false })
        { BaseAddress = address, Timeout = TimeSpan.FromSeconds(1) };
        var timeout = Stopwatch.StartNew();
        while (timeout.Elapsed < TimeSpan.FromSeconds(12))
        {
            if (service.HasExited)
                throw new InvalidOperationException(service.StandardError.ReadToEnd());
            try
            {
                var response = client.GetFromJsonAsync<JsonElement>("health").GetAwaiter().GetResult();
                if (response.TryGetProperty("mode", out var mode) && mode.GetString() == "desktop" &&
                    response.TryGetProperty("pid", out var pid) && pid.TryGetInt32(out int id) && id == service.Id)
                    return;
            }
            catch (Exception error) when (error is HttpRequestException or TaskCanceledException or JsonException) { }
            Thread.Sleep(150);
        }
        throw new TimeoutException("The local service did not respond.");
    }

    private static async void ImportHistory(string servicePath, string database)
    {
        using var picker = new OpenFileDialog { Filter = "MusicStats JSONL (*.jsonl)|*.jsonl", Title = "Импорт истории MusicStats" };
        if (picker.ShowDialog() != DialogResult.OK) return;
        try
        {
            using var importer = StartService(servicePath, database, "--import-file", picker.FileName);
            var output = importer.StandardOutput.ReadToEndAsync();
            var errors = importer.StandardError.ReadToEndAsync();
            await importer.WaitForExitAsync();
            if (importer.ExitCode != 0) throw new InvalidOperationException(await errors);
            using var result = JsonDocument.Parse(await output);
            MessageBox.Show($"Добавлено событий: {result.RootElement.GetProperty("saved").GetInt32()}\nУже было в истории: {result.RootElement.GetProperty("duplicate").GetInt32()}",
                "MusicStats", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }
        catch (Exception error)
        {
            MessageBox.Show("Не удалось импортировать историю.\n" + error.Message,
                "MusicStats", MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }
    }
}
