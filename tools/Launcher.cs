using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

internal static class Launcher
{
    private static void StartMouseBridge(string root, string profile, Process emulator)
    {
        string executable = Path.Combine(root, "MOUSE_CE212.exe");
        if (!File.Exists(executable))
            throw new FileNotFoundException("MOUSE_CE212.exe is missing from the run folder.");
        string pidFile = Path.Combine(profile, "mouse.pid");
        string targetFile = Path.Combine(profile, "mouse-target.pid");
        int id;
        if (ProcessTools.TryReadPid(pidFile, out id))
        {
            int target;
            if (ProcessTools.Matches(id, executable) &&
                ProcessTools.TryReadPid(targetFile, out target) && target == emulator.Id) return;
        }
        ProcessTools.ClearError(root, "MOUSE_ERROR.txt");
        ProcessStartInfo start = new ProcessStartInfo(executable, emulator.Id.ToString());
        start.WorkingDirectory = root;
        start.UseShellExecute = false;
        start.CreateNoWindow = true;
        start.WindowStyle = ProcessWindowStyle.Hidden;
        using (Process bridge = Process.Start(start)) ProcessTools.SetBelowNormal(bridge);
        // The bridge records its own PID after acquiring its per-target mutex.
        // No process is killed because a PID file points to an older instance.
    }

    private delegate bool EnumCallback(IntPtr window, IntPtr parameter);
    [DllImport("user32.dll")] private static extern bool EnumWindows(EnumCallback callback, IntPtr parameter);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr window, out uint process);
    [DllImport("user32.dll")] private static extern bool ShowWindow(IntPtr window, int command);
    [DllImport("user32.dll")] private static extern bool PostMessage(IntPtr window, uint message, IntPtr wparam, IntPtr lparam);

    [STAThread]
    private static int Main(string[] arguments)
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string profile = Path.Combine(root, "flycast");
        string executable = Path.Combine(profile, "flycast.exe");
        string pidFile = Path.Combine(profile, "last.pid");
        try
        {
            ProcessTools.ClearError(root, "START_ERROR.txt");
            int existingId = ProcessTools.FindMatchingProcess(executable, pidFile);
            if (arguments.Length > 0 && arguments[0] == "--stop")
            {
                if (existingId != 0)
                    EnumWindows(delegate(IntPtr window, IntPtr parameter)
                    {
                        uint owner;
                        GetWindowThreadProcessId(window, out owner);
                        if (owner == existingId)
                            PostMessage(window, 0x0010, IntPtr.Zero, IntPtr.Zero);
                        return true;
                    }, IntPtr.Zero);
                return 0;
            }
            if (existingId != 0)
            {
                using (Process existing = Process.GetProcessById(existingId))
                    StartMouseBridge(root, profile, existing);
                return 0;
            }
            string disc = Path.Combine(root, "disc", "disc.gdi");
            if (!File.Exists(executable) || !File.Exists(disc))
                throw new FileNotFoundException("Keep START_CE212.exe, the flycast folder and the disc folder together.");
            foreach (string name in new string[] { "SavePath", "SavestatePath", "VMUPath", "MappingsPath", "BiosPath" })
                Directory.CreateDirectory(Path.Combine(profile, name));
            string config = File.ReadAllText(Path.Combine(profile, "emu.cfg.template"), Encoding.UTF8)
                .Replace("@PROFILE@", profile).Replace("@DISC@", Path.GetDirectoryName(disc));
            File.WriteAllText(Path.Combine(profile, "emu.cfg"), config, new UTF8Encoding(false));
            ProcessStartInfo start = new ProcessStartInfo(executable, "\"" + disc + "\"");
            start.WorkingDirectory = profile;
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            start.WindowStyle = ProcessWindowStyle.Minimized;
            Process process = Process.Start(start);
            ProcessTools.SetBelowNormal(process);
            File.WriteAllText(pidFile, process.Id.ToString());
            File.WriteAllText(Path.Combine(root, "last-start.txt"),
                DateTime.UtcNow.ToString("o") + " PID=" + process.Id + Environment.NewLine);
            StartMouseBridge(root, profile, process);
            for (int count = 0; count < 60 && ProcessTools.IsRunning(process.Id); count++)
            {
                EnumWindows(delegate(IntPtr window, IntPtr parameter)
                {
                    uint owner;
                    GetWindowThreadProcessId(window, out owner);
                    if (owner == process.Id)
                        ShowWindow(window, 7); // Minimize without activating the host window.
                    return true;
                }, IntPtr.Zero);
                Thread.Sleep(100);
            }
            process.Dispose();
            return 0;
        }
        catch (Exception error)
        {
            ProcessTools.SaveError(root, "START_ERROR.txt", error);
            return 1;
        }
    }
}
