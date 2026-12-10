using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;

internal sealed record PlayerLayout(Rectangle Track, Rectangle TrackRank, Rectangle Session, Rectangle Artist, string? ArtistName)
{
    internal static PlayerLayout For(Rectangle area, int dpi, string title)
    {
        int Pixels(int value) => (value * dpi + 48) / 96;
        bool wide = area.Width >= Pixels(1040);
        bool wave = title.Contains("собираем музыку для вас", StringComparison.OrdinalIgnoreCase);
        int sidebarWidth = Pixels(222);
        const string artistTitleSuffix = " — слушать онлайн";
        int suffix = title.IndexOf(artistTitleSuffix, StringComparison.OrdinalIgnoreCase);
        string? artistName = suffix > 0 && title.IndexOf(" на Яндекс Музыке", suffix, StringComparison.OrdinalIgnoreCase) >= 0
            ? title[..suffix].Trim() : null;

        var track = Rectangle.Empty;
        var trackRank = Rectangle.Empty;
        if (wave && wide && area.Height >= Pixels(650))
        {
            // Below the transport controls on the wave screen.
            int width = Pixels(460);
            int center = (sidebarWidth + area.Width) / 2 + (area.Width - sidebarWidth) / 6;
            track = new(area.Left + center - width / 2, area.Top + area.Height * 86 / 100, width, Pixels(23));
            trackRank = new(track.X, track.Top - Pixels(16), width, Pixels(21));
        }
        else if (!wave && wide && area.Height >= Pixels(620))
        {
            // Use the blank space between the heart and the right-hand player controls.
            int width = Pixels(174);
            int left = area.Right - Pixels(365);
            if (area.Width >= Pixels(1160))
            {
                track = new(left, area.Bottom - Pixels(58), width, Pixels(20));
                trackRank = new(left, area.Bottom - Pixels(39), width, Pixels(19));
            }
        }

        var session = wide && area.Height >= Pixels(650)
            ? new Rectangle(area.Left + Pixels(23), area.Bottom - Pixels(112), Pixels(193), Pixels(24))
            : Rectangle.Empty;
        // The line between the public listener count and the artist controls.
        var artist = artistName is not null && wide && area.Height >= Pixels(540)
            ? new Rectangle(area.Left + Pixels(478), area.Top + Pixels(225), Pixels(360), Pixels(24))
            : Rectangle.Empty;
        return new(track, trackRank, session, artist, artistName);
    }
}

internal static class PlayerWindow
{
    internal static (IntPtr Handle, Rectangle Area, int Dpi, string Title) Foreground()
    {
        var window = GetForegroundWindow();
        if (window == IntPtr.Zero || GetWindowThreadProcessId(window, out uint id) == 0)
            return default;
        try
        {
            using var process = Process.GetProcessById((int)id);
            if (process.ProcessName is not ("Яндекс Музыка" or "YandexMusic" or "Yandex Music") ||
                !GetWindowRect(window, out var bounds))
                return default;
            var area = Rectangle.FromLTRB(bounds.Left, bounds.Top, bounds.Right, bounds.Bottom);
            int dpi = (int)GetDpiForWindow(window);
            var title = new StringBuilder(512);
            GetWindowText(window, title, title.Capacity);
            return (window, area, dpi > 0 ? dpi : 96, title.ToString());
        }
        catch (ArgumentException) { return default; }
        catch (InvalidOperationException) { return default; }
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Rect { public int Left, Top, Right, Bottom; }

    [DllImport("user32.dll")] private static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr window, out uint processId);
    [DllImport("user32.dll")] private static extern uint GetDpiForWindow(IntPtr window);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int GetWindowText(IntPtr window, StringBuilder title, int maximum);
    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GetWindowRect(IntPtr window, out Rect bounds);
}
