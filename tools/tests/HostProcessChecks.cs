using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Threading;

// These checks use two inert, windowless fixtures, never a real emulator.
// The checker is x86 and its fixtures are x64: the original MainModule-based
// process validation failed across exactly this boundary.
internal static class HostProcessChecks
{
    private static readonly List<Process> owned = new List<Process>();
    private static int checks;

    private static void Require(bool passed, string name)
    {
        if (!passed) throw new InvalidOperationException(name);
        checks++;
        Console.WriteLine("PASS " + name);
    }

    private static Process Start(string executable, string arguments)
    {
        ProcessStartInfo start = new ProcessStartInfo(executable, arguments);
        start.UseShellExecute = false;
        start.CreateNoWindow = true;
        start.WindowStyle = ProcessWindowStyle.Hidden;
        start.WorkingDirectory = Path.GetDirectoryName(executable);
        Process process = Process.Start(start);
        ProcessTools.SetBelowNormal(process);
        owned.Add(process);
        return process;
    }

    private static bool WaitFile(string file, int milliseconds)
    {
        DateTime end = DateTime.UtcNow.AddMilliseconds(milliseconds);
        while (!File.Exists(file) && DateTime.UtcNow < end) Thread.Sleep(50);
        return File.Exists(file);
    }

    private static int Main(string[] arguments)
    {
        string build = arguments[0];
        string root = Path.Combine(build, "checks-" + Guid.NewGuid().ToString("N"));
        string first = Path.Combine(root, "local"), second = Path.Combine(root, "other");
        Directory.CreateDirectory(Path.Combine(first, "flycast"));
        Directory.CreateDirectory(Path.Combine(second, "flycast"));
        string localImage = Path.Combine(first, "flycast\\flycast.exe");
        string otherImage = Path.Combine(second, "flycast\\flycast.exe");
        string fixture = Path.Combine(build, "HostProcessFixture.exe");
        File.Copy(fixture, localImage); File.Copy(fixture, otherImage);
        File.Copy(Path.Combine(build, "START_CE212.exe"), Path.Combine(first, "START_CE212.exe"));
        File.Copy(Path.Combine(build, "MOUSE_CE212.exe"), Path.Combine(first, "MOUSE_CE212.exe"));
        try
        {
            Process local = Start(localImage, "hold");
            Process other = Start(otherImage, "hold");
            string image;
            Require(IntPtr.Size == 4 && ProcessTools.TryGetImagePath(local.Id, out image) &&
                String.Equals(image, localImage, StringComparison.OrdinalIgnoreCase), "x86 queries x64 executable path");
            Require(!ProcessTools.Matches(other.Id, localImage), "same executable name in another folder is rejected");
            Require(!ProcessTools.Matches(4, localImage) && !ProcessTools.Matches(Int32.MaxValue, localImage),
                "inaccessible and stale PIDs do not throw");
            string pidFile = Path.Combine(first, "flycast\\last.pid");
            File.WriteAllText(pidFile, "4");
            Require(ProcessTools.FindMatchingProcess(localImage, pidFile) == local.Id, "stale PID falls back to local process discovery");
            File.WriteAllText(Path.Combine(first, "flycast\\mouse.pid"), "4");
            File.WriteAllText(Path.Combine(first, "flycast\\mouse-target.pid"), local.Id.ToString());
            Process launcher = Start(Path.Combine(first, "START_CE212.exe"), "");
            Require(launcher.WaitForExit(6000) && launcher.ExitCode == 0 && !File.Exists(Path.Combine(first, "START_ERROR.txt")),
                "launcher starts with an inaccessible old mouse PID");
            string mousePid = Path.Combine(first, "flycast\\mouse.pid");
            int bridgeId = 0;
            DateTime deadline = DateTime.UtcNow.AddSeconds(5);
            while (DateTime.UtcNow < deadline)
            {
                if (ProcessTools.TryReadPid(mousePid, out bridgeId) &&
                    ProcessTools.Matches(bridgeId, Path.Combine(first, "MOUSE_CE212.exe"))) break;
                Thread.Sleep(50);
            }
            Require(bridgeId > 4 && ProcessTools.Matches(bridgeId, Path.Combine(first, "MOUSE_CE212.exe")),
                "mouse helper records its own PID");
            owned.Add(Process.GetProcessById(bridgeId));
            Process duplicate = Start(Path.Combine(first, "MOUSE_CE212.exe"), "");
            Require(duplicate.WaitForExit(3000) && duplicate.ExitCode == 0, "direct launch discovers Flycast and reuses its mouse helper");
            Require(ProcessTools.IsRunning(local.Id) && ProcessTools.IsRunning(other.Id), "process discovery does not terminate either fixture");

            string direct = Path.Combine(root, "direct");
            Directory.CreateDirectory(direct);
            File.Copy(Path.Combine(build, "MOUSE_CE212.exe"), Path.Combine(direct, "MOUSE_CE212.exe"));
            File.Copy(fixture, Path.Combine(direct, "START_CE212.exe"));
            Process mouse = Start(Path.Combine(direct, "MOUSE_CE212.exe"), "");
            Require(mouse.WaitForExit(3000) && mouse.ExitCode == 0 && WaitFile(Path.Combine(direct, "launcher-called.txt"), 3000)
                && !File.Exists(Path.Combine(direct, "MOUSE_ERROR.txt")), "no-argument mouse startup invokes local launcher when needed");
            Console.WriteLine("CHECKS_OK count=" + checks);
            return 0;
        }
        catch (Exception error) { Console.WriteLine(error); return 1; }
        finally
        {
            foreach (Process process in owned)
            {
                try { if (!process.HasExited) process.Kill(); process.WaitForExit(2000); }
                catch (ArgumentException) { }
                catch (InvalidOperationException) { }
                process.Dispose();
            }
        }
    }
}
