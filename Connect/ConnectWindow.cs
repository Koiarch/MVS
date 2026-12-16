using System.Runtime.InteropServices;

namespace MimicConnect;

internal sealed partial class ConnectWindow : Form
{
    private static readonly Color Mint = Color.FromArgb(126, 242, 207);
    private static readonly Color Quiet = Color.FromArgb(180, 196, 220);
    private readonly Label status = new();
    private readonly Label code = new();
    private readonly Label hint = new();
    private readonly Button allow = new();
    private readonly Button cancel = new();
    private readonly NotifyIcon tray = new();
    private readonly ContextMenuStrip menu = new();
    private readonly ToolStripMenuItem trayState = new() { Enabled = false };
    private readonly ToolStripMenuItem trayStop = new();
    private readonly Icon idleIcon = DrawIcon(Mint);
    private readonly Icon pendingIcon = DrawIcon(Color.Gold);
    private readonly Icon cameraIcon = DrawIcon(Color.FromArgb(255, 94, 104));
    private readonly Icon testIcon = DrawIcon(Color.FromArgb(161, 175, 255));
    private Session? current;

    public ConnectWindow()
    {
        Text = "Mimic Connect";
        AutoScaleMode = AutoScaleMode.Dpi;
        AutoScaleDimensions = new SizeF(96, 96);
        ClientSize = new Size(524, 368);
        FormBorderStyle = FormBorderStyle.FixedSingle;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = Color.FromArgb(17, 21, 31);
        ForeColor = Color.White;
        Font = new Font("Segoe UI", 11);
        Icon = idleIcon;
        AddText(new Label { Text = "MIMIC   /   CONNECT" }, 24, 26, 10, Mint);
        AddText(status, 59, 42, 18, ForeColor);
        AddText(code, 104, 60, 28, Mint);
        AddText(hint, 174, 102, 11, Quiet, false);
        AddButton(cancel, 28, Color.FromArgb(43, 54, 77), ForeColor);
        AddButton(allow, 270, Mint, BackColor);
        allow.Text = "Allow this session";
        allow.Click += (_, _) => current?.Allow();
        cancel.Click += (_, _) => Stop();
        menu.Items.Add(trayState);
        menu.Items.Add("Open Mimic Connect", null, (_, _) => Restore());
        menu.Items.Add(trayStop);
        menu.Items.Add(new ToolStripSeparator());
#if MIMIC_INSTALLER
        AddUpdateControls();
#endif
        menu.Items.Add("Quit", null, (_, _) => Close());
        trayStop.Click += (_, _) => Stop();
        tray.ContextMenuStrip = menu;
        tray.MouseClick += (_, e) => { if (e.Button == MouseButtons.Left) Restore(); };
        Resize += (_, _) => { if (WindowState == FormWindowState.Minimized) Hide(); };
        FormClosing += (_, _) => { current?.End("stopped"); tray.Visible = false; };
        Render(null);
        tray.Visible = true;
    }

    private void Stop() => current?.End(current.Challenge == null ? "stopped" : "denied");

    private void Restore()
    {
        WindowState = FormWindowState.Normal;
        Show();
        BringToFront();
        Activate();
    }

    [DllImport("user32.dll")]
    private static extern bool DestroyIcon(IntPtr icon);

    private static Icon DrawIcon(Color accent)
    {
        using var image = new Bitmap(32, 32);
        using var brush = new SolidBrush(accent);
        using (var g = Graphics.FromImage(image))
        {
            g.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
            g.FillEllipse(brush, 0, 0, 32, 32);
            g.FillRectangle(Brushes.Black, 7, 11, 4, 10);
            g.FillRectangle(Brushes.Black, 14, 6, 4, 20);
            g.FillRectangle(Brushes.Black, 21, 9, 4, 14);
        }
        var handle = image.GetHicon();
        try { return (Icon)Icon.FromHandle(handle).Clone(); }
        finally { DestroyIcon(handle); }
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing && !IsDisposed)
        {
            tray.Dispose();
            menu.Dispose();
            idleIcon.Dispose();
            pendingIcon.Dispose();
            cameraIcon.Dispose();
            testIcon.Dispose();
        }
        base.Dispose(disposing);
    }

    private void AddText(Label label, int y, int height, float size, Color color, bool bold = true)
    {
        label.SetBounds(28, y, 468, height);
        label.ForeColor = color;
        label.Font = new Font(Font.FontFamily, size, bold ? FontStyle.Bold : FontStyle.Regular);
        Controls.Add(label);
    }

    private void AddButton(Button button, int x, Color background, Color text)
    {
        button.SetBounds(x, 290, 226, 48);
        button.BackColor = background;
        button.ForeColor = text;
        button.FlatStyle = FlatStyle.Flat;
        button.FlatAppearance.BorderSize = 0;
        button.Cursor = Cursors.Hand;
        Controls.Add(button);
    }

    public void Display(Session? session)
    {
        try { BeginInvoke(() => Render(session)); }
        catch (InvalidOperationException) { session?.End("stopped"); }
    }

    private void Render(Session? session)
    {
        if (session?.Ended == true) return;
        current = session;
        bool pending = session?.Challenge != null;
        TopMost = pending;
        trayState.Text = session == null ? "Ready · Camera off" : pending ? "Camera approval requested" :
            session.Camera ? "Webcam session active" : "Avatar test · Camera off";
        tray.Text = "Mimic Connect · " + trayState.Text;
        tray.Icon = session == null ? idleIcon : pending ? pendingIcon : session.Camera ? cameraIcon : testIcon;
        trayStop.Enabled = session != null;
        trayStop.Text = pending ? "Deny request" : "Stop";
        allow.Visible = pending;
        cancel.Visible = session != null;
        cancel.Text = pending ? "Deny" : "Stop";
        code.Text = session?.Challenge ?? (session?.Camera == true ? "Allowed" : "Camera off");
        if (session == null)
        {
            status.Text = "Ready for Mimic";
            hint.Text = "In Mimic, choose Test avatar to try tracking without a camera, or Start webcam to request access. Minimize to the tray to keep Connect running.";
        }
        else if (pending)
        {
            status.Text = "Allow webcam access?";
            hint.Text = "Compare these six digits with the code in Mimic. Allow only if you requested this session and both codes match. Deny any unexpected request.";
            Restore();
            cancel.Focus();
        }
        else
        {
            status.Text = session.Camera ? "Webcam session" : "Avatar test";
            hint.Text = session.Camera
                ? "Tracking runs on this PC. Click Stop or close this window to release the webcam. The next request will need your approval."
                : "Tracking uses saved avatar images. Click Stop to finish the test and keep Connect ready for another session.";
        }
    }
}
