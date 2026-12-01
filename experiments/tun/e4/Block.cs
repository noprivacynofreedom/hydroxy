// Throwaway test code (TUN test 4). Blocks outbound connections for a short, limited time.
//   Block.exe --mode dynamic|static --seconds N [--allow-program PATH]... [--allow-cidr CIDR]...
//             [--allow-interface LUID]... [--block-dns] --confirmed
// dynamic: Windows removes the rules when this program ends, however it ends.
// static:  the rules stay if this program dies. A separate Unblock.exe timer is started FIRST.
// Neither survives a restart of Windows.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Threading;

class Block
{
    static int Main(string[] args)
    {
        string mode = null; int seconds = 0; bool confirmed = false;
        var programs = new List<string>();
        var ranges = new List<string>();
        var adapters = new List<ulong>();
        bool blockDns = false;
        for (int i = 0; i < args.Length; i++)
        {
            if (args[i] == "--confirmed") { confirmed = true; continue; }
            if (args[i] == "--block-dns") { blockDns = true; continue; }
            if (i + 1 >= args.Length) return Fail("missing value for " + args[i]);
            string value = args[i + 1];
            if (args[i] == "--mode") mode = value;
            else if (args[i] == "--seconds") int.TryParse(value, out seconds);
            else if (args[i] == "--allow-program") programs.Add(value);
            else if (args[i] == "--allow-cidr") ranges.Add(value);
            else if (args[i] == "--allow-interface")
            {
                ulong luid;
                if (!ulong.TryParse(value, out luid) || luid == 0) return Fail("bad adapter ID: " + value);
                adapters.Add(luid);
            }
            else return Fail("unknown option " + args[i]);
            i++;
        }
        if (mode != "dynamic" && mode != "static") return Fail("--mode must be dynamic or static");
        if (seconds < 5 || seconds > 120) return Fail("--seconds must be 5 to 120");
        if (!confirmed) return Fail("not confirmed");

        string wrong = Wfp.CheckLayout();
        if (wrong != null) return Fail("layout check failed: " + wrong);
        string unblock = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "Unblock.exe");
        if (!File.Exists(unblock)) return Fail("Unblock.exe is not beside Block.exe");
        foreach (string program in programs)
            if (!File.Exists(program)) return Fail("no such program: " + program);

        try
        {
            foreach (string range in ranges) { System.Net.IPAddress a; int bits; Wfp.ParseRange(range, out a, out bits); }
            if (mode == "static")
            {
                var timer = new ProcessStartInfo(unblock, "--after " + (seconds + 10));
                timer.UseShellExecute = true;               // its own process: it outlives this one
                timer.WindowStyle = ProcessWindowStyle.Hidden;
                if (Process.Start(timer) == null) return Fail("the safety timer did not start");
            }
            IntPtr engine = Wfp.Open(mode == "dynamic");
            try
            {
                Console.WriteLine("blocking: " + Wfp.Block(engine, programs, ranges, adapters, blockDns) + " rules, " + mode + ", " + seconds + " s");
                Thread.Sleep(seconds * 1000);
                Console.WriteLine("removed " + Wfp.RemoveAll(engine) + " filters");
            }
            finally { Wfp.Close(engine); }
            return 0;
        }
        catch (Exception e) { return Fail(e.Message); }
    }

    static int Fail(string why) { Console.WriteLine("Block.exe: " + why); return 2; }
}
