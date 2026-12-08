using System;
using System.IO;
using System.Threading;

internal static class HostProcessFixture
{
    private static int Main(string[] arguments)
    {
        if (arguments.Length > 0 && arguments[0] == "hold") Thread.Sleep(60000);
        else File.WriteAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "launcher-called.txt"), "called");
        return 0;
    }
}
