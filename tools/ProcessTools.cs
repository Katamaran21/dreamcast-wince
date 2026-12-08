using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;

// Query the executable through the kernel, not by walking the target's PEB and
// module list. This works across x86/x64 and during process startup. A stale,
// reused, inaccessible or exited PID is simply not a matching process.
internal static class ProcessTools
{
    private const uint QueryLimitedInformation = 0x1000;
    private const uint StillActive = 259;

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern IntPtr OpenProcess(uint access, bool inherit, int processId);
    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode,
        EntryPoint = "QueryFullProcessImageNameW")]
    private static extern bool QueryFullProcessImageName(IntPtr process, uint flags,
        StringBuilder name, ref uint characters);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool GetExitCodeProcess(IntPtr process, out uint code);
    [DllImport("kernel32.dll")]
    private static extern bool CloseHandle(IntPtr handle);

    internal static string NormalizePath(string path)
    {
        if (path.StartsWith(@"\\?\", StringComparison.Ordinal)) path = path.Substring(4);
        return Path.GetFullPath(path).TrimEnd(Path.DirectorySeparatorChar);
    }

    internal static bool TryGetImagePath(int id, out string image)
    {
        image = null;
        if (id <= 0) return false;
        IntPtr handle = OpenProcess(QueryLimitedInformation, false, id);
        if (handle == IntPtr.Zero) return false;
        try
        {
            uint code;
            if (!GetExitCodeProcess(handle, out code) || code != StillActive) return false;
            StringBuilder buffer = new StringBuilder(32768);
            uint length = (uint)buffer.Capacity;
            if (!QueryFullProcessImageName(handle, 0, buffer, ref length) || length == 0) return false;
            image = NormalizePath(buffer.ToString());
            return true;
        }
        finally { CloseHandle(handle); }
    }

    internal static bool Matches(int id, string executable)
    {
        string image;
        return TryGetImagePath(id, out image) && String.Equals(image,
            NormalizePath(executable), StringComparison.OrdinalIgnoreCase);
    }

    internal static bool IsRunning(int id)
    {
        if (id <= 0) return false;
        IntPtr handle = OpenProcess(QueryLimitedInformation, false, id);
        if (handle == IntPtr.Zero) return false;
        try
        {
            uint code;
            return GetExitCodeProcess(handle, out code) && code == StillActive;
        }
        finally { CloseHandle(handle); }
    }

    internal static bool TryReadPid(string file, out int id)
    {
        id = 0;
        try { return Int32.TryParse(File.ReadAllText(file).Trim(), out id) && id > 0; }
        catch (IOException) { return false; }
        catch (UnauthorizedAccessException) { return false; }
    }

    internal static int FindMatchingProcess(string executable, string pidFile)
    {
        int id;
        if (TryReadPid(pidFile, out id) && Matches(id, executable)) return id;
        Process[] candidates = Process.GetProcessesByName(Path.GetFileNameWithoutExtension(executable));
        int found = 0;
        try
        {
            foreach (Process candidate in candidates)
            {
                int candidateId = candidate.Id;
                if (Matches(candidateId, executable) && (found == 0 || candidateId < found)) found = candidateId;
            }
        }
        finally { foreach (Process candidate in candidates) candidate.Dispose(); }
        return found;
    }

    internal static void SetBelowNormal(Process process)
    {
        try { process.PriorityClass = ProcessPriorityClass.BelowNormal; }
        catch (InvalidOperationException) { }
        catch (Win32Exception) { }
    }

    internal static string MouseMutexName(string folder, int target)
    {
        byte[] data = Encoding.UTF8.GetBytes(NormalizePath(folder).ToUpperInvariant());
        using (SHA256 hash = SHA256.Create())
            return @"Local\DreamcastCE212.Mouse." +
                BitConverter.ToString(hash.ComputeHash(data)).Replace("-", "") + "." + target;
    }

    internal static void ClearError(string root, string name)
    {
        try { File.Delete(Path.Combine(root, name)); }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }

    internal static void SaveError(string root, string name, Exception error)
    {
        try { File.WriteAllText(Path.Combine(root, name), error.ToString(), new UTF8Encoding(false)); }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }
}
