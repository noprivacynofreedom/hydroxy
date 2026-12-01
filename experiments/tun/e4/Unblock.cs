// Throwaway test code (TUN test 4). THE WAY BACK: removes every Droxy test rule and nothing else.
//   Unblock.exe              remove now (run as administrator)
//   Unblock.exe --after N    wait N seconds, then remove
//   Unblock.exe --selftest   check the memory layout only; needs no rights, changes nothing
using System;
using System.Threading;

class Unblock
{
    static int Main(string[] args)
    {
        string wrong = Wfp.CheckLayout();
        if (wrong != null) { Console.WriteLine("layout check FAILED: " + wrong); return 2; }
        if (args.Length == 1 && args[0] == "--selftest") { Console.WriteLine("layout check passed"); return 0; }

        if (args.Length == 2 && args[0] == "--after")
        {
            int seconds;
            if (!int.TryParse(args[1], out seconds) || seconds < 1 || seconds > 150) { Console.WriteLine("bad --after"); return 2; }
            Thread.Sleep(seconds * 1000);
        }
        else if (args.Length != 0) { Console.WriteLine("unknown option"); return 2; }

        for (int attempt = 1; ; attempt++)
        {
            try
            {
                IntPtr engine = Wfp.Open(false);
                try { Console.WriteLine("removed " + Wfp.RemoveAll(engine) + " filters"); }
                finally { Wfp.Close(engine); }
                return 0;
            }
            catch (Exception e)
            {
                Console.WriteLine("could not remove: " + e.Message);
                if (attempt == 5) { Console.WriteLine("RESTART WINDOWS to clear the rules."); return 1; }
                Thread.Sleep(2000);
            }
        }
    }
}
