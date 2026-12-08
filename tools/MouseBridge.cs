using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

internal static class MouseBridge
{
    private const uint MouseCommand = 8;
    private static string root, profile;

    [StructLayout(LayoutKind.Sequential)]
    private struct Point { public int X, Y; }
    [StructLayout(LayoutKind.Sequential)]
    private struct Rect { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential)]
    private struct MouseData
    {
        public Point Point;
        public uint Data, Flags, Time;
        public UIntPtr Extra;
    }
    [StructLayout(LayoutKind.Sequential)]
    private struct CursorInfo
    {
        public uint Size, Flags;
        public IntPtr Cursor;
        public Point Point;
    }
    private delegate bool EnumCallback(IntPtr window, IntPtr parameter);
    private delegate IntPtr HookCallback(int code, IntPtr message, IntPtr data);
    [DllImport("user32.dll")] private static extern bool EnumWindows(EnumCallback callback, IntPtr parameter);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr window, out uint process);
    [DllImport("user32.dll")] private static extern int GetWindowText(IntPtr window, StringBuilder title, int count);
    [DllImport("user32.dll")] private static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] private static extern bool IsIconic(IntPtr window);
    [DllImport("user32.dll")] private static extern bool GetClientRect(IntPtr window, out Rect rect);
    [DllImport("user32.dll")] private static extern bool IsWindow(IntPtr window);
    [DllImport("user32.dll")] private static extern bool GetCursorPos(out Point point);
    [DllImport("user32.dll")] private static extern bool GetCursorInfo(ref CursorInfo info);
    [DllImport("user32.dll")] private static extern bool ScreenToClient(IntPtr window, ref Point point);
    [DllImport("user32.dll")] private static extern bool ClientToScreen(IntPtr window, ref Point point);
    [DllImport("user32.dll")] private static extern bool SetProcessDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")] private static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
    [DllImport("shcore.dll")] private static extern int SetProcessDpiAwareness(int awareness);
    [DllImport("user32.dll")] private static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] private static extern bool SetWindowPos(IntPtr window, IntPtr after, int x, int y, int width, int height, uint flags);
    [DllImport("user32.dll")] private static extern int GetWindowLong(IntPtr window, int index);
    [DllImport("user32.dll")] private static extern IntPtr SendMessage(IntPtr window, uint message, IntPtr wparam, IntPtr lparam);
    [DllImport("user32.dll")] private static extern short GetAsyncKeyState(int key);
    [DllImport("user32.dll", SetLastError = true)] private static extern IntPtr SetWindowsHookEx(int kind, HookCallback callback, IntPtr module, uint thread);
    [DllImport("user32.dll")] private static extern bool UnhookWindowsHookEx(IntPtr hook);
    [DllImport("user32.dll")] private static extern IntPtr CallNextHookEx(IntPtr hook, int code, IntPtr message, IntPtr data);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] private static extern IntPtr GetModuleHandle(string name);
    [DllImport("kernel32.dll", SetLastError = true)] private static extern IntPtr OpenProcess(uint access, bool inherit, int process);
    [DllImport("kernel32.dll")] private static extern bool CloseHandle(IntPtr handle);
    [DllImport("kernel32.dll", SetLastError = true)] private static extern bool ReadProcessMemory(IntPtr process, IntPtr address, byte[] data, UIntPtr size, out UIntPtr done);
    [DllImport("kernel32.dll", SetLastError = true)] private static extern bool WriteProcessMemory(IntPtr process, IntPtr address, byte[] data, UIntPtr size, out UIntPtr done);

    private struct Input
    {
        public int X, Y, Wheel;
        public uint Buttons;
        public Input(int x, int y, uint buttons, int wheel)
        {
            X = x; Y = y; Buttons = buttons; Wheel = wheel;
        }
    }

    private sealed class GuestMemory : IDisposable
    {
        private IntPtr handle, address;
        public GuestMemory(Process process)
        {
            if (IntPtr.Size != 8)
                throw new InvalidOperationException("The mouse bridge requires 64-bit Windows.");
            string expected = Path.GetFullPath(Path.Combine(profile, "flycast.exe"));
            if (!ProcessTools.Matches(process.Id, expected))
                throw new InvalidOperationException("The target is not this folder's Flycast.");
            handle = OpenProcess(0x1038, false, process.Id);
            if (handle == IntPtr.Zero)
                throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
            try
            {
                DateTime deadline = DateTime.UtcNow.AddSeconds(35);
                while (ProcessTools.IsRunning(process.Id) && DateTime.UtcNow < deadline)
                {
                    try
                    {
                    string log;
                    using (FileStream stream = new FileStream(Path.Combine(profile, "flycast.log"), FileMode.Open, FileAccess.Read, FileShare.ReadWrite))
                    using (StreamReader reader = new StreamReader(stream))
                        log = reader.ReadToEnd();
                    MatchCollection matches = Regex.Matches(log, @"RAM\((16|32) MB\) ([0-9A-F]+) VRAM");
                    if (matches.Count > 0)
                    {
                        Match match = matches[matches.Count - 1];
                        int ramBytes = Int32.Parse(match.Groups[1].Value) * 1024 * 1024;
                        long ram = Convert.ToInt64(match.Groups[2].Value, 16);
                        byte[] data = Read(new IntPtr(ram), ramBytes);
                        for (int offset = 0; offset <= data.Length - 652; offset += 4)
                            if (U32(data, offset) == 0xDC2125A5 && U32(data, offset + 4) == 0x5A523144
                                && U32(data, offset + 8) > 0 && U32(data, offset + 12) <= 7
                                && U32(data, offset + 92) == 640 && U32(data, offset + 96) == 480
                                && U32(data, offset + 100) <= 1)
                            {
                                address = new IntPtr(ram + offset);
                                return;
                            }
                    }
                    }
                    catch (IOException) { }
                    catch (System.ComponentModel.Win32Exception) { }
                    Thread.Sleep(250);
                }
                if (!ProcessTools.IsRunning(process.Id)) throw new OperationCanceledException();
                throw new TimeoutException("The CE desktop input record did not become ready.");
            }
            catch { Dispose(); throw; }
        }
        public void Dispose()
        {
            if (handle != IntPtr.Zero) { CloseHandle(handle); handle = IntPtr.Zero; }
        }
        private byte[] Read(IntPtr source, int count)
        {
            byte[] data = new byte[count]; UIntPtr done;
            if (!ReadProcessMemory(handle, source, data, new UIntPtr((uint)count), out done) || done.ToUInt64() != (ulong)count)
                throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
            return data;
        }
        private void Write(int offset, byte[] data)
        {
            UIntPtr done;
            if (!WriteProcessMemory(handle, new IntPtr(address.ToInt64() + offset), data, new UIntPtr((uint)data.Length), out done)
                || done.ToUInt64() != (ulong)data.Length)
                throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
        }
        public byte[] State()
        {
            byte[] data = Read(address, 140);
            if (U32(data, 0) != 0xDC2125A5 || U32(data, 4) != 0x5A523144)
                throw new InvalidOperationException("The CE input record changed.");
            return data;
        }
        public bool Send(Input input)
        {
            if (input.X < 0 || input.X >= 640 || input.Y < 0 || input.Y >= 480 || input.Buttons > 7)
                throw new ArgumentOutOfRangeException("input");
            if (U32(State(), 104) != 0) return false;
            byte[] data = new byte[16];
            Buffer.BlockCopy(BitConverter.GetBytes(input.X), 0, data, 0, 4);
            Buffer.BlockCopy(BitConverter.GetBytes(input.Y), 0, data, 4, 4);
            Buffer.BlockCopy(BitConverter.GetBytes(input.Buttons), 0, data, 8, 4);
            Buffer.BlockCopy(BitConverter.GetBytes(input.Wheel), 0, data, 12, 4);
            Write(108, data);
            Write(104, BitConverter.GetBytes(MouseCommand));
            return true;
        }
    }

    private static uint U32(byte[] data, int offset) { return BitConverter.ToUInt32(data, offset); }

    private static void EnablePhysicalCoordinates()
    {
        // WH_MOUSE_LL supplies physical screen pixels. The timer and client
        // rectangle must use the same pixels even at 150% or mixed monitor DPI.
        try
        {
            if (SetProcessDpiAwarenessContext(new IntPtr(-4))) return;
            if (SetThreadDpiAwarenessContext(new IntPtr(-4)) != IntPtr.Zero) return;
        }
        catch (EntryPointNotFoundException) { }
        try { if (SetProcessDpiAwareness(2) == 0) return; }
        catch (DllNotFoundException) { }
        catch (EntryPointNotFoundException) { }
        SetProcessDPIAware();
    }

    private static IntPtr FindFlycastWindow(int processId)
    {
        IntPtr result = IntPtr.Zero;
        EnumWindows(delegate(IntPtr candidate, IntPtr parameter)
        {
            uint owner; GetWindowThreadProcessId(candidate, out owner);
            if (owner != processId) return true;
            StringBuilder title = new StringBuilder(256);
            if (GetWindowText(candidate, title, title.Capacity) > 0
                && title.ToString().StartsWith("Flycast", StringComparison.Ordinal)
                && !title.ToString().Contains("Serial Output")) result = candidate;
            return true;
        }, IntPtr.Zero);
        return result;
    }

    private static bool MapScreenPoint(IntPtr window, Point screen, bool requireForeground, out int x, out int y)
    {
        x = y = 0;
        if (window == IntPtr.Zero || !IsWindow(window) || IsIconic(window)
            || (requireForeground && GetForegroundWindow() != window)) return false;
        Rect rect;
        if (!GetClientRect(window, out rect) || !ScreenToClient(window, ref screen)) return false;
        double width = rect.Right - rect.Left, height = rect.Bottom - rect.Top;
        double scale = Math.Min(width / 640, height / 480);
        if (scale <= 0) return false;
        double gx = (screen.X - (width - 640 * scale) / 2) / scale;
        double gy = (screen.Y - (height - 480 * scale) / 2) / scale;
        if (gx < 0 || gy < 0 || gx >= 640 || gy >= 480) return false;
        x = (int)gx; y = (int)gy;
        return true;
    }

    private sealed class PointerOverlay : Form
    {
        public PointerOverlay()
        {
            FormBorderStyle = FormBorderStyle.None;
            ShowInTaskbar = false;
            StartPosition = FormStartPosition.Manual;
            AutoScaleMode = AutoScaleMode.None;
            BackColor = TransparencyKey = Color.Magenta;
            ClientSize = Cursors.Arrow.Size;
            Location = new System.Drawing.Point(-32000, -32000);
            Text = "Pocket PC mouse pointer";
        }
        protected override bool ShowWithoutActivation { get { return true; } }
        protected override CreateParams CreateParams
        {
            get
            {
                CreateParams parameters = base.CreateParams;
                // Transparent, layered, tool window, no activation. It never
                // receives a click or takes focus from Flycast or another app.
                parameters.ExStyle |= 0x20 | 0x80000 | 0x80 | 0x08000000;
                return parameters;
            }
        }
        protected override void WndProc(ref Message message)
        {
            if (message.Msg == 0x84) { message.Result = new IntPtr(-1); return; }
            if (message.Msg == 0x21) { message.Result = new IntPtr(3); return; }
            base.WndProc(ref message);
        }
        protected override void OnPaint(PaintEventArgs arguments)
        {
            Cursors.Arrow.Draw(arguments.Graphics, new Rectangle(System.Drawing.Point.Empty, ClientSize));
        }
        public void UpdatePointer(Point point, bool active)
        {
            CursorInfo info = new CursorInfo();
            info.Size = (uint)Marshal.SizeOf(typeof(CursorInfo));
            // Keep the native cursor when visible. Pocket PC is a stylus OS,
            // so supply an arrow when neither the guest nor SDL draws one.
            if (!active || !GetCursorInfo(ref info) || (info.Flags & 1) != 0)
            {
                if (Visible) Hide();
                return;
            }
            if (!Visible) Show();
            SetWindowPos(Handle, new IntPtr(-1), point.X, point.Y, Width, Height, 0x10 | 0x40);
        }
    }

    private static void CheckMapping(Process process)
    {
        IntPtr window = FindFlycastWindow(process.Id);
        Rect rect; Point origin = new Point();
        if (window == IntPtr.Zero || !GetClientRect(window, out rect) || !ClientToScreen(window, ref origin))
            throw new InvalidOperationException("Flycast's client window is not ready.");
        double width = rect.Right - rect.Left, height = rect.Bottom - rect.Top;
        double scale = Math.Min(width / 640, height / 480);
        if (scale < 1 || IsIconic(window)) throw new InvalidOperationException("Restore Flycast before checking its pointer mapping.");
        StringBuilder report = new StringBuilder();
        report.AppendLine("Client=" + width + "x" + height + " physical pixels");
        report.AppendLine("Origin=" + origin.X + "," + origin.Y);
        int[,] targets = { {162, 18}, {140, 0}, {320, 240}, {499, 479}, {203, 150}, {639, 0}, {0, 479} };
        for (int index = 0; index < targets.GetLength(0); ++index)
        {
            Point point = new Point();
            point.X = origin.X + (int)Math.Ceiling((width - 640 * scale) / 2 + targets[index, 0] * scale);
            point.Y = origin.Y + (int)Math.Ceiling((height - 480 * scale) / 2 + targets[index, 1] * scale);
            int x, y;
            if (!MapScreenPoint(window, point, false, out x, out y)
                || x != targets[index, 0] || y != targets[index, 1])
                throw new InvalidOperationException("Physical screen-to-guest coordinate check failed.");
            report.AppendLine("Screen=" + point.X + "," + point.Y + " Framebuffer=" + x + "," + y);
        }
        int outsideX, outsideY;
        Point outside = new Point(); outside.X = origin.X - 1; outside.Y = origin.Y - 1;
        if (MapScreenPoint(window, outside, false, out outsideX, out outsideY))
            throw new InvalidOperationException("Coordinates outside Flycast were accepted.");
        using (PointerOverlay pointer = new PointerOverlay())
        using (Bitmap bitmap = new Bitmap(pointer.Width, pointer.Height))
        {
            IntPtr foreground = GetForegroundWindow();
            pointer.Show(); // Its initial location is outside every desktop.
            if ((GetWindowLong(pointer.Handle, -20) & 0x080800a0) != 0x080800a0
                || SendMessage(pointer.Handle, 0x84, IntPtr.Zero, IntPtr.Zero).ToInt64() != -1
                || SendMessage(pointer.Handle, 0x21, IntPtr.Zero, IntPtr.Zero).ToInt64() != 3
                || GetForegroundWindow() != foreground)
                throw new InvalidOperationException("The pointer overlay could interfere with host clicks or focus.");
            pointer.DrawToBitmap(bitmap, new Rectangle(System.Drawing.Point.Empty, bitmap.Size));
            bitmap.Save(Path.Combine(root, "MOUSE_POINTER_TEST.png"));
            pointer.UpdatePointer(origin, false);
            if (pointer.Visible) throw new InvalidOperationException("The inactive pointer overlay remained visible.");
        }
        report.AppendLine("Mapping=PASS; outside=ignored");
        report.AppendLine("Pointer=PASS; transparent clicks; no activation; hides when inactive");
        File.WriteAllText(Path.Combine(root, "MOUSE_MAPPING_TEST.txt"), report.ToString(), new UTF8Encoding(false));
    }

    private sealed class BridgeContext : ApplicationContext
    {
        private readonly Process process;
        private readonly GuestMemory memory;
        private readonly System.Windows.Forms.Timer timer;
        private readonly Queue<Input> edges = new Queue<Input>();
        private readonly HookCallback callback;
        private readonly PointerOverlay pointer;
        private IntPtr window, hook;
        private Input current;
        private Input? movement;
        private DateTime lastSent = DateTime.MinValue;

        public BridgeContext(Process process, GuestMemory memory)
        {
            this.process = process; this.memory = memory;
            callback = MouseHook;
            pointer = new PointerOverlay();
            current = new Input(320, 240, 0, 0);
            timer = new System.Windows.Forms.Timer();
            timer.Interval = 15;
            timer.Tick += Tick;
            timer.Start();
        }
        private IntPtr FindWindow()
        {
            return FindFlycastWindow(process.Id);
        }
        private bool Map(Point screen, out int x, out int y)
        {
            return MapScreenPoint(window, screen, true, out x, out y);
        }
        private void Offer(Input input)
        {
            if (input.Buttons != current.Buttons || input.Wheel != 0)
            {
                edges.Enqueue(input);
                movement = null;
            }
            else if (input.X != current.X || input.Y != current.Y)
                movement = input;
            current = new Input(input.X, input.Y, input.Buttons, 0);
        }
        private IntPtr MouseHook(int code, IntPtr message, IntPtr parameter)
        {
            if (code >= 0)
            {
                MouseData data = (MouseData)Marshal.PtrToStructure(parameter, typeof(MouseData));
                int x, y;
                if (Map(data.Point, out x, out y))
                {
                    uint buttons = current.Buttons;
                    int wheel = 0, kind = message.ToInt32();
                    switch (kind)
                    {
                        case 0x0201: buttons |= 1; break;
                        case 0x0202: buttons &= ~1u; break;
                        case 0x0204: buttons |= 2; break;
                        case 0x0205: buttons &= ~2u; break;
                        case 0x0207: buttons |= 4; break;
                        case 0x0208: buttons &= ~4u; break;
                        case 0x020A: wheel = (short)(data.Data >> 16); break;
                    }
                    Offer(new Input(x, y, buttons, wheel));
                    pointer.UpdatePointer(data.Point, true);
                }
            }
            return CallNextHookEx(hook, code, message, parameter);
        }
        private void Tick(object sender, EventArgs arguments)
        {
            try
            {
                if (!ProcessTools.IsRunning(process.Id)) { ExitThread(); return; }
                if (window == IntPtr.Zero || !IsWindow(window)) window = FindWindow();
                Point point; int x, y;
                bool active = GetCursorPos(out point) && Map(point, out x, out y);
                pointer.UpdatePointer(point, active);
                if (active)
                {
                    if (hook == IntPtr.Zero)
                    {
                        hook = SetWindowsHookEx(14, callback, GetModuleHandle(null), 0);
                        if (hook == IntPtr.Zero)
                            throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
                    }
                    uint buttons = 0;
                    if (GetAsyncKeyState(1) < 0) buttons |= 1;
                    if (GetAsyncKeyState(2) < 0) buttons |= 2;
                    if (GetAsyncKeyState(4) < 0) buttons |= 4;
                    // Resynchronize on activation; hooks preserve short clicks between timer ticks.
                    Map(point, out x, out y);
                    Offer(new Input(x, y, buttons, 0));
                }
                else
                {
                    if (hook != IntPtr.Zero) { UnhookWindowsHookEx(hook); hook = IntPtr.Zero; }
                    if (current.Buttons != 0) Offer(new Input(current.X, current.Y, 0, 0));
                    movement = null;
                }
                Input? next = edges.Count > 0 ? (Input?)edges.Peek() : movement;
                if (!next.HasValue && active && (DateTime.UtcNow - lastSent).TotalMilliseconds >= 100)
                    next = current;
                if (next.HasValue && memory.Send(next.Value))
                {
                    if (edges.Count > 0) edges.Dequeue(); else movement = null;
                    lastSent = DateTime.UtcNow;
                }
            }
            catch (Exception error)
            {
                if (ProcessTools.IsRunning(process.Id)) ProcessTools.SaveError(root, "MOUSE_ERROR.txt", error);
                ExitThread();
            }
        }
        protected override void ExitThreadCore()
        {
            timer.Stop(); timer.Dispose();
            if (hook != IntPtr.Zero) { UnhookWindowsHookEx(hook); hook = IntPtr.Zero; }
            pointer.Dispose();
            base.ExitThreadCore();
        }
    }

    [STAThread]
    private static int Main(string[] arguments)
    {
        EnablePhysicalCoordinates();
        root = AppDomain.CurrentDomain.BaseDirectory;
        profile = Path.Combine(root, "flycast");
        try
        {
            int target;
            if (arguments.Length == 0)
            {
                target = ProcessTools.FindMatchingProcess(Path.Combine(profile, "flycast.exe"),
                    Path.Combine(profile, "last.pid"));
                if (target == 0)
                {
                    string launcher = Path.Combine(root, "START_CE212.exe");
                    if (!File.Exists(launcher)) launcher = Path.Combine(root, "START_XPLORER.exe");
                    if (!File.Exists(launcher))
                        throw new FileNotFoundException("Keep the mouse helper beside START_CE212.exe or START_XPLORER.exe.");
                    ProcessStartInfo start = new ProcessStartInfo(launcher);
                    start.WorkingDirectory = root;
                    start.UseShellExecute = false;
                    start.CreateNoWindow = true;
                    start.WindowStyle = ProcessWindowStyle.Hidden;
                    using (Process launched = Process.Start(start)) ProcessTools.SetBelowNormal(launched);
                    return 0;
                }
            }
            else if (!Int32.TryParse(arguments[0], out target) || target <= 0)
                throw new ArgumentException("The optional first argument must be the Flycast PID.");

            bool screenTest = arguments.Length > 1 && arguments[1] == "--test-screen";
            bool mappingTest = arguments.Length > 1 && arguments[1] == "--check-mapping";
            bool testing = arguments.Length > 1 && (arguments[1] == "--test" || screenTest || mappingTest);
            bool created;
            using (Mutex singleton = new Mutex(true, ProcessTools.MouseMutexName(profile, target), out created))
            {
            if (!created && !testing) return 0;
            if (!testing)
            {
                ProcessTools.ClearError(root, "MOUSE_ERROR.txt");
                File.WriteAllText(Path.Combine(profile, "mouse.pid"), Process.GetCurrentProcess().Id.ToString());
                File.WriteAllText(Path.Combine(profile, "mouse-target.pid"), target.ToString());
            }
            using (Process process = Process.GetProcessById(target))
            {
            if (mappingTest)
            {
                if (!ProcessTools.Matches(target, Path.Combine(profile, "flycast.exe")))
                    throw new InvalidOperationException("The target is not this folder's Flycast.");
                CheckMapping(process);
                return 0;
            }
            using (GuestMemory memory = new GuestMemory(process))
            {
                if (testing)
                {
                    if (arguments.Length < 5 || (arguments.Length - 2) % 3 != 0)
                        throw new ArgumentException("--test requires X Y BUTTONS triples.");
                    for (int index = 2; index < arguments.Length; index += 3)
                    {
                        Input input = new Input(Int32.Parse(arguments[index]), Int32.Parse(arguments[index + 1]),
                                                UInt32.Parse(arguments[index + 2]), 0);
                        if (screenTest)
                        {
                            Point screen = new Point(); screen.X = input.X; screen.Y = input.Y;
                            int x, y;
                            if (!MapScreenPoint(FindFlycastWindow(target), screen, false, out x, out y))
                                throw new ArgumentOutOfRangeException("screen", "The point is outside Flycast's display.");
                            input.X = x; input.Y = y;
                        }
                        DateTime deadline = DateTime.UtcNow.AddSeconds(3);
                        while (!memory.Send(input))
                        {
                            if (DateTime.UtcNow > deadline) throw new TimeoutException("The mouse mailbox is busy.");
                            Thread.Sleep(10);
                        }
                        while (U32(memory.State(), 104) != 0)
                        {
                            if (DateTime.UtcNow > deadline) throw new TimeoutException("CE did not accept pointer input.");
                            Thread.Sleep(10);
                        }
                        byte[] state = memory.State();
                        if (U32(state, 124) != 1 || U32(state, 128) != 0)
                            throw new InvalidOperationException("CE rejected pointer input.");
                        Thread.Sleep(60);
                    }
                    Thread.Sleep(100);
                    byte[] final = memory.State();
                    File.WriteAllText(Path.Combine(root, "MOUSE_TEST.txt"),
                        "Packets=" + ((arguments.Length - 2) / 3) + Environment.NewLine +
                        "Coordinates=" + (screenTest ? "physical screen -> client -> framebuffer" : "framebuffer") + Environment.NewLine +
                        "DI=" + U32(final, 32) + "," + U32(final, 36) + Environment.NewLine +
                        "GWES=" + U32(final, 40) + "," + U32(final, 44) + Environment.NewLine +
                        "ButtonEdges=" + U32(final, 56) + Environment.NewLine, new UTF8Encoding(false));
                    return 0;
                }
                Application.SetUnhandledExceptionMode(UnhandledExceptionMode.ThrowException);
                using (BridgeContext context = new BridgeContext(process, memory))
                {
                    Application.Run(context);
                }
            }
            }
            }
            return 0;
        }
        catch (OperationCanceledException) { return 0; }
        catch (Exception error)
        {
            ProcessTools.SaveError(root, "MOUSE_ERROR.txt", error);
            return 1;
        }
    }
}
