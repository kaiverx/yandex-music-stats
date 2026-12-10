using System.Runtime.InteropServices;
using System.Windows.Automation;

internal sealed record ArtistTrackRow(string AccessibleName, Rectangle Area, int TitleSpace);

internal static class ArtistTrackRows
{
    internal static ArtistTrackRow[] Read(Rectangle player, int dpi)
    {
        int Pixels(int value) => (value * dpi + 48) / 96;
        if (player.Width < Pixels(1160) || player.Height < Pixels(670)) return [];
        var walker = TreeWalker.RawViewWalker;
        try
        {
            // Start at the first track in the wide artist layout, then follow its actual siblings.
            var point = new System.Windows.Point(player.Left + Pixels(315), player.Top + Pixels(411));
            var element = AutomationElement.FromPoint(point);
            for (int ancestor = 0; element is not null && ancestor < 5; ancestor++)
            {
                if (TryRow(element, player, dpi, out _)) break;
                element = walker.GetParent(element);
            }

            var rows = new List<ArtistTrackRow>();
            while (element is not null && rows.Count < 5 && TryRow(element, player, dpi, out var row))
            {
                rows.Add(row);
                element = walker.GetNextSibling(element);
            }
            return rows.ToArray();
        }
        catch (Exception error) when (error is ElementNotAvailableException or COMException or InvalidOperationException or ArgumentException)
        {
            return [];
        }
    }

    private static bool TryRow(AutomationElement element, Rectangle player, int dpi, out ArtistTrackRow row)
    {
        row = null!;
        var current = element.Current;
        if (current.ControlType != ControlType.Custom || current.IsOffscreen) return false;
        var bounds = current.BoundingRectangle;
        if (bounds.IsEmpty || bounds.Width < 360 * dpi / 96 || bounds.Width > player.Width * .62 ||
            bounds.Height < 40 * dpi / 96 || bounds.Height > 70 * dpi / 96 ||
            bounds.Top < player.Top + 338 * dpi / 96 || bounds.Bottom > player.Bottom - 95 * dpi / 96 ||
            string.IsNullOrWhiteSpace(current.Name)) return false;

        var caption = new Rectangle((int)bounds.Right - 255 * dpi / 96, (int)bounds.Top + 2 * dpi / 96,
            160 * dpi / 96, 23 * dpi / 96);
        if (!player.Contains(caption)) return false;
        row = new(current.Name, caption, caption.Left - (int)bounds.Left - 66 * dpi / 96);
        return true;
    }
}
