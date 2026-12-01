// Throwaway test code (TUN test 4). Can this program open a TCP connection?
//   Reach.exe ADDRESS PORT [LOCAL-ADDRESS]     exit 0 = connected, 1 = not
// With LOCAL-ADDRESS it ties itself to the real network adapter first.
using System;
using System.Net;
using System.Net.Sockets;

class Reach
{
    static int Main(string[] args)
    {
        try
        {
            var target = IPAddress.Parse(args[0]);
            using (var socket = new Socket(target.AddressFamily, SocketType.Stream, ProtocolType.Tcp))
            {
                if (args.Length > 2) socket.Bind(new IPEndPoint(IPAddress.Parse(args[2]), 0));
                var wait = socket.BeginConnect(target, int.Parse(args[1]), null, null);
                if (!wait.AsyncWaitHandle.WaitOne(4000)) return 1;
                socket.EndConnect(wait);
                return 0;
            }
        }
        catch (Exception) { return 1; }
    }
}
