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
