using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.Runtime.InteropServices;

internal sealed class OverlaySurface : Form
{
    internal sealed record Caption(Rectangle Area, string Text, bool Center = false, Color? Ink = null);
    private Caption[] previous = [];
    private int previousDpi;

    internal OverlaySurface()
    {
        Text = "MusicStats";
        FormBorderStyle = FormBorderStyle.None;
        ShowInTaskbar = false;
        StartPosition = FormStartPosition.Manual;
        TopMost = true;
    }

    protected override bool ShowWithoutActivation => true;
    protected override CreateParams CreateParams
    {
        get
        {
            var parameters = base.CreateParams;
            parameters.ExStyle |= 0x08000000 | 0x00080000 | 0x00000020; // No activate, layered, click-through.
            return parameters;
        }
    }

    internal void Present(Rectangle area, int dpi, params Caption[] captions)
    {
        captions = captions.Where(caption => !caption.Area.IsEmpty && caption.Text.Length > 0).ToArray();
        if (captions.Length == 0)
        {
            if (Visible) Hide();
            return;
        }
        if (Visible && Bounds == area && dpi == previousDpi && captions.SequenceEqual(previous)) return;

        using var bitmap = new Bitmap(area.Width, area.Height, PixelFormat.Format32bppPArgb);
        using (var graphics = Graphics.FromImage(bitmap))
        using (var font = new Font("Segoe UI", 13 * dpi / 96f, FontStyle.Bold, GraphicsUnit.Pixel))
        using (var shadow = new SolidBrush(Color.FromArgb(230, 0, 0, 0)))
        using (var text = new SolidBrush(Color.FromArgb(255, 242, 245, 249)))
        using (var format = new StringFormat { LineAlignment = StringAlignment.Center, Trimming = StringTrimming.EllipsisCharacter,
                                               FormatFlags = StringFormatFlags.NoWrap })
        {
            graphics.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
            graphics.CompositingMode = CompositingMode.SourceOver;
            foreach (var caption in captions)
            {
                var rect = caption.Area;
                rect.Offset(-area.X, -area.Y);
                format.Alignment = caption.Center ? StringAlignment.Center : StringAlignment.Near;
                for (int x = -1; x <= 1; x++)
                    for (int y = -1; y <= 1; y++)
                        if (x != 0 || y != 0)
                            graphics.DrawString(caption.Text, font, shadow,
                                new Rectangle(rect.X + x, rect.Y + y, rect.Width, rect.Height), format);
                using var customInk = caption.Ink is { } ink ? new SolidBrush(ink) : null;
                graphics.DrawString(caption.Text, font, customInk ?? text, rect, format);
            }
        }

        Bounds = area;
        var window = Handle;
        var memory = CreateCompatibleDC(IntPtr.Zero);
        var header = new BitmapHeader
        {
            Size = (uint)Marshal.SizeOf<BitmapHeader>(), Width = bitmap.Width, Height = -bitmap.Height, Planes = 1, BitCount = 32
        };
        var buffer = CreateDIBSection(memory, ref header, 0, out var pixels, IntPtr.Zero, 0);
        if (buffer == IntPtr.Zero) { DeleteDC(memory); return; }
        var original = SelectObject(memory, buffer);
        try
        {
            var data = bitmap.LockBits(new Rectangle(Point.Empty, bitmap.Size), ImageLockMode.ReadOnly, PixelFormat.Format32bppPArgb);
            try
            {
                var row = new byte[bitmap.Width * 4];
                for (int y = 0; y < bitmap.Height; y++)
                {
                    Marshal.Copy(data.Scan0 + y * data.Stride, row, 0, row.Length);
                    Marshal.Copy(row, 0, pixels + y * row.Length, row.Length);
                }
            }
            finally { bitmap.UnlockBits(data); }

            var destination = area.Location;
            var size = area.Size;
            var origin = Point.Empty;
            var blend = new Blend { ConstantAlpha = 255, AlphaFormat = 1 };
            if (UpdateLayeredWindow(window, IntPtr.Zero, ref destination, ref size, memory, ref origin, 0, ref blend, 2))
            {
                if (!Visible) Show();
                previous = captions;
                previousDpi = dpi;
            }
        }
        finally
        {
            SelectObject(memory, original);
            DeleteObject(buffer);
            DeleteDC(memory);
        }
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct BitmapHeader
    {
        public uint Size;
        public int Width, Height;
        public ushort Planes, BitCount;
        public uint Compression, ImageSize;
        public int XPixelsPerMeter, YPixelsPerMeter;
        public uint ColorsUsed, ColorsImportant;
    }

    [StructLayout(LayoutKind.Sequential, Pack = 1)]
    private struct Blend { public byte Operation, Flags, ConstantAlpha, AlphaFormat; }

    [DllImport("gdi32.dll")] private static extern IntPtr CreateCompatibleDC(IntPtr dc);
    [DllImport("gdi32.dll")] private static extern IntPtr CreateDIBSection(IntPtr dc, ref BitmapHeader header,
        uint usage, out IntPtr pixels, IntPtr section, uint offset);
    [DllImport("gdi32.dll")] private static extern IntPtr SelectObject(IntPtr dc, IntPtr obj);
    [DllImport("gdi32.dll")] private static extern bool DeleteObject(IntPtr obj);
    [DllImport("gdi32.dll")] private static extern bool DeleteDC(IntPtr dc);
    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool UpdateLayeredWindow(IntPtr hwnd, IntPtr destinationDc, ref Point destination,
        ref Size size, IntPtr sourceDc, ref Point source, int colorKey, ref Blend blend, int flags);
}
