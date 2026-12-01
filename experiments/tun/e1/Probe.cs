// Throwaway test program (TUN test 1). It changes nothing.
// It reports whether it runs elevated and whether it sees the test setting.
// Exit code: 10, plus 1 if elevated, plus 2 if it sees the test setting.
using System;
using System.Security.Principal;

class Probe
{
    static int Main(string[] args)
    {
        bool elevated = new WindowsPrincipal(WindowsIdentity.GetCurrent())
            .IsInRole(WindowsBuiltInRole.Administrator);
        bool sees = args.Length > 0
            && Environment.GetEnvironmentVariable("COR_PROFILER") == args[0];
        Console.WriteLine("Elevated: " + (elevated ? "yes" : "no"));
        Console.WriteLine("Sees the test setting: " + (sees ? "yes" : "no"));
        Console.WriteLine("Press Enter to close.");
        Console.ReadLine();
        return 10 + (elevated ? 1 : 0) + (sees ? 2 : 0);
    }
}
