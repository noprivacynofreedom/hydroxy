// Throwaway test code (TUN test 4). Shared Windows Filtering Platform calls.
// Every object carries Droxy's own provider ID, so removal finds all of them and nothing else.
// Nothing here is boot-persistent: restarting Windows clears every rule.
using System;
using System.Collections.Generic;
using System.Net;
using System.Net.Sockets;
using System.Runtime.InteropServices;

static class Wfp
{
    public static readonly Guid Provider = new Guid("7d1b6c52-3a0e-4f7a-9b4e-d20f5a1c8e10");
    public static readonly Guid Sublayer = new Guid("7d1b6c52-3a0e-4f7a-9b4e-d20f5a1c8e11");

    static readonly Guid ConnectV4 = new Guid("c38d57d1-05a7-4c33-904f-7fbceee60e82");
    static readonly Guid ConnectV6 = new Guid("4a72393b-319f-44bc-84c3-ba54dcb3b6b4");
    static readonly Guid CondApp = new Guid("d78e1e87-8644-4ea5-9437-d809ecefc971");
    static readonly Guid CondRemoteAddress = new Guid("b235ae9a-1d64-49b8-a44c-5ff3d9095045");
    static readonly Guid CondRemotePort = new Guid("c35a604d-d22b-4e1a-91b4-68f674ee674b");
    static readonly Guid CondLocalPort = new Guid("0c1ba1af-5765-453f-af22-a8f791ac775b");
    static readonly Guid CondProtocol = new Guid("3971ef2b-623e-4f9a-8cb1-6e79b806b9a7");
    static readonly Guid CondFlags = new Guid("632ce23b-5167-435c-86d7-e903684aa80c");
    static readonly Guid CondLocalInterface = new Guid("4cd62a49-59c3-4969-b7f3-bda5d32890a4");

    const uint ActionBlock = 0x1001, ActionPermit = 0x1002;
    const int TypeUint8 = 1, TypeUint16 = 2, TypeUint32 = 3, TypeUint64 = 4, TypeByteBlob = 12, TypeV4Mask = 0x100, TypeV6Mask = 0x101;
    const int MatchEqual = 0, MatchFlagsAllSet = 6;
    const uint LoopbackFlag = 1;
    const uint SubLayerNotFound = 0x80320007, ProviderNotFound = 0x80320005, FilterNotFound = 0x80320003;

    [StructLayout(LayoutKind.Sequential)] struct Display
    {
        [MarshalAs(UnmanagedType.LPWStr)] public string name;
        [MarshalAs(UnmanagedType.LPWStr)] public string description;
    }
    [StructLayout(LayoutKind.Sequential)] struct DisplayRaw { public IntPtr name; public IntPtr description; }
    [StructLayout(LayoutKind.Sequential)] struct Blob { public uint size; public IntPtr data; }
    // FWP_VALUE0 and FWP_CONDITION_VALUE0: a type, then a pointer-sized union.
    [StructLayout(LayoutKind.Sequential)] struct Value { public int type; public IntPtr data; }
    [StructLayout(LayoutKind.Sequential)] struct Condition { public Guid field; public int match; public Value value; }
    [StructLayout(LayoutKind.Sequential)] struct FilterAction { public uint type; public Guid filterType; }
    [StructLayout(LayoutKind.Sequential)] struct Session
    {
        public Guid key; public Display display; public uint flags; public uint wait; public uint processId;
        public IntPtr sid; public IntPtr user; public int kernel;
    }
    [StructLayout(LayoutKind.Sequential)] struct ProviderInfo
    {
        public Guid key; public Display display; public uint flags; public Blob data; public IntPtr serviceName;
    }
    [StructLayout(LayoutKind.Sequential)] struct SublayerInfo
    {
        public Guid key; public Display display; public uint flags; public IntPtr providerKey; public Blob data;
        public ushort weight;
    }
    [StructLayout(LayoutKind.Sequential)] struct Filter
    {
        public Guid key; public DisplayRaw display; public uint flags; public IntPtr providerKey; public Blob providerData;
        public Guid layer; public Guid sublayer; public Value weight; public uint conditionCount; public IntPtr conditions;
        public FilterAction action; public ulong context1; public ulong context2; public IntPtr reserved;
        public ulong id; public Value effectiveWeight;
    }

    [DllImport("fwpuclnt.dll", CharSet = CharSet.Unicode)] static extern uint FwpmEngineOpen0(string server, uint authn, IntPtr identity, ref Session session, out IntPtr engine);
    [DllImport("fwpuclnt.dll")] static extern uint FwpmEngineClose0(IntPtr engine);
    [DllImport("fwpuclnt.dll")] static extern uint FwpmTransactionBegin0(IntPtr engine, uint flags);
    [DllImport("fwpuclnt.dll")] static extern uint FwpmTransactionCommit0(IntPtr engine);
    [DllImport("fwpuclnt.dll")] static extern uint FwpmTransactionAbort0(IntPtr engine);
    [DllImport("fwpuclnt.dll")] static extern uint FwpmProviderAdd0(IntPtr engine, ref ProviderInfo provider, IntPtr sd);
    [DllImport("fwpuclnt.dll")] static extern uint FwpmProviderDeleteByKey0(IntPtr engine, ref Guid key);
    [DllImport("fwpuclnt.dll")] static extern uint FwpmSubLayerAdd0(IntPtr engine, ref SublayerInfo sublayer, IntPtr sd);
    [DllImport("fwpuclnt.dll")] static extern uint FwpmSubLayerDeleteByKey0(IntPtr engine, ref Guid key);
    [DllImport("fwpuclnt.dll")] static extern uint FwpmFilterAdd0(IntPtr engine, ref Filter filter, IntPtr sd, out ulong id);
    [DllImport("fwpuclnt.dll")] static extern uint FwpmFilterDeleteById0(IntPtr engine, ulong id);
    [DllImport("fwpuclnt.dll")] static extern uint FwpmFilterCreateEnumHandle0(IntPtr engine, IntPtr template, out IntPtr handle);
    [DllImport("fwpuclnt.dll")] static extern uint FwpmFilterEnum0(IntPtr engine, IntPtr handle, uint wanted, out IntPtr entries, out uint count);
    [DllImport("fwpuclnt.dll")] static extern uint FwpmFilterDestroyEnumHandle0(IntPtr engine, IntPtr handle);
    [DllImport("fwpuclnt.dll", CharSet = CharSet.Unicode)] static extern uint FwpmGetAppIdFromFileName0(string path, out IntPtr blob);
    [DllImport("fwpuclnt.dll")] static extern void FwpmFreeMemory0(ref IntPtr memory);

    // Checks the memory layout against the Windows 64-bit sizes. Needs no rights and touches nothing.
    public static string CheckLayout()
    {
        if (IntPtr.Size != 8) return "not a 64-bit process";
        var expected = new Dictionary<Type, int> {
            { typeof(Value), 16 }, { typeof(Condition), 40 }, { typeof(FilterAction), 20 }, { typeof(Session), 72 },
            { typeof(ProviderInfo), 64 }, { typeof(SublayerInfo), 72 }, { typeof(Filter), 200 } };
        foreach (var pair in expected)
        {
            int size = Marshal.SizeOf(pair.Key);
            if (size != pair.Value) return pair.Key.Name + " is " + size + " bytes, expected " + pair.Value;
        }
        return null;
    }

    static void Check(uint code, string what)
    {
        if (code != 0) throw new Exception(what + " failed with 0x" + code.ToString("X8"));
    }

    public static IntPtr Open(bool dynamic)
    {
        var session = new Session();
        session.display.name = "Droxy test";
        session.flags = dynamic ? 1u : 0u;     // dynamic: Windows removes the rules when this program ends
        session.wait = 15000;
        IntPtr engine;
        Check(FwpmEngineOpen0(null, 10, IntPtr.Zero, ref session, out engine), "opening the filtering engine");
        return engine;
    }

    public static void Close(IntPtr engine) { FwpmEngineClose0(engine); }

    // ---- removal -------------------------------------------------------------------------------------------

    public static int RemoveAll(IntPtr engine)
    {
        var mine = new List<ulong>();
        IntPtr handle;
        Check(FwpmFilterCreateEnumHandle0(engine, IntPtr.Zero, out handle), "listing filters");
        try
        {
            while (true)
            {
                IntPtr entries; uint count;
                Check(FwpmFilterEnum0(engine, handle, 256, out entries, out count), "listing filters");
                for (int i = 0; i < count; i++)
                {
                    var filter = (Filter)Marshal.PtrToStructure(Marshal.ReadIntPtr(entries, i * IntPtr.Size), typeof(Filter));
                    if (filter.providerKey != IntPtr.Zero && (Guid)Marshal.PtrToStructure(filter.providerKey, typeof(Guid)) == Provider)
                        mine.Add(filter.id);
                }
                if (entries != IntPtr.Zero) FwpmFreeMemory0(ref entries);
                if (count < 256) break;
            }
        }
        finally { FwpmFilterDestroyEnumHandle0(engine, handle); }

        int removed = 0;
        foreach (ulong id in mine)
        {
            uint code = FwpmFilterDeleteById0(engine, id);
            if (code == FilterNotFound) continue;
            Check(code, "removing a filter");
            removed++;
        }
        Guid sub = Sublayer, provider = Provider;
        uint result = FwpmSubLayerDeleteByKey0(engine, ref sub);
        if (result != SubLayerNotFound) Check(result, "removing the sublayer");
        result = FwpmProviderDeleteByKey0(engine, ref provider);
        if (result != ProviderNotFound) Check(result, "removing the provider");
        return removed;
    }

    // ---- adding --------------------------------------------------------------------------------------------

    sealed class Rules : IDisposable
    {
        public readonly List<IntPtr> memory = new List<IntPtr>();
        public IntPtr Copy<T>(T item)
        {
            IntPtr p = Marshal.AllocHGlobal(Marshal.SizeOf(typeof(T)));
            Marshal.StructureToPtr(item, p, false);
            memory.Add(p);
            return p;
        }
        public IntPtr Bytes(byte[] data)
        {
            IntPtr p = Marshal.AllocHGlobal(data.Length);
            Marshal.Copy(data, 0, p, data.Length);
            memory.Add(p);
            return p;
        }
        public IntPtr Text(string text)
        {
            IntPtr p = Marshal.StringToHGlobalUni(text);
            memory.Add(p);
            return p;
        }
        public void Dispose() { foreach (IntPtr p in memory) Marshal.FreeHGlobal(p); }
    }

    static Condition Make(Guid field, int type, IntPtr data, int match = MatchEqual)
    {
        var c = new Condition();
        c.field = field; c.match = match; c.value.type = type; c.value.data = data;
        return c;
    }

    static void Add(IntPtr engine, Rules rules, string name, Guid layer, uint action, byte weight, params Condition[] conditions)
    {
        var filter = new Filter();
        filter.display.name = rules.Text("Droxy test: " + name);
        filter.providerKey = rules.Copy(Provider);
        filter.layer = layer;
        filter.sublayer = Sublayer;
        filter.weight.type = TypeUint8;
        filter.weight.data = (IntPtr)weight;
        filter.action.type = action;
        if (conditions.Length > 0)
        {
            int size = Marshal.SizeOf(typeof(Condition));
            IntPtr list = Marshal.AllocHGlobal(size * conditions.Length);
            rules.memory.Add(list);
            for (int i = 0; i < conditions.Length; i++)
                Marshal.StructureToPtr(conditions[i], IntPtr.Add(list, i * size), false);
            filter.conditions = list;
            filter.conditionCount = (uint)conditions.Length;
        }
        ulong id;
        Check(FwpmFilterAdd0(engine, ref filter, IntPtr.Zero, out id), "adding the rule \"" + name + "\"");
    }

    // "192.168.1.0/24" or "fe80::/10". Refuses anything wide enough to open the internet.
    public static void ParseRange(string text, out IPAddress address, out int bits)
    {
        string[] parts = text.Split('/');
        if (parts.Length != 2 || !IPAddress.TryParse(parts[0], out address) || !int.TryParse(parts[1], out bits))
            throw new ArgumentException("not an address range: " + text);
        bool v4 = address.AddressFamily == AddressFamily.InterNetwork;
        if (bits < (v4 ? 4 : 8) || bits > (v4 ? 32 : 128)) throw new ArgumentException("range too wide or invalid: " + text);
    }

    // Weights inside Droxy's sublayer: this PC, DHCP, allowed programs and the tunnel adapter (14) win over the
    // DNS block (13), which wins over the home network (12), which wins over "block everything else" (1).
    public static int Block(IntPtr engine, IList<string> programs, IList<string> ranges, IList<ulong> adapters, bool blockDns)
    {
        using (var rules = new Rules())
        {
            Check(FwpmTransactionBegin0(engine, 0), "starting the change");
            bool done = false;
            int added = 0;
            try
            {
                var provider = new ProviderInfo();
                provider.key = Provider;
                provider.display.name = "Droxy test";
                Check(FwpmProviderAdd0(engine, ref provider, IntPtr.Zero), "adding the provider");
                var sublayer = new SublayerInfo();
                sublayer.key = Sublayer;
                sublayer.display.name = "Droxy test";
                sublayer.providerKey = rules.Copy(Provider);
                sublayer.weight = 0xFFFE;
                Check(FwpmSubLayerAdd0(engine, ref sublayer, IntPtr.Zero), "adding the sublayer");

                foreach (Guid layer in new[] { ConnectV4, ConnectV6 })
                {
                    bool v4 = layer == ConnectV4;
                    Add(engine, rules, "allow this PC itself", layer, ActionPermit, 14,
                        Make(CondFlags, TypeUint32, (IntPtr)LoopbackFlag, MatchFlagsAllSet));
                    Add(engine, rules, "allow DHCP", layer, ActionPermit, 14,
                        Make(CondProtocol, TypeUint8, (IntPtr)17),
                        Make(CondLocalPort, TypeUint16, (IntPtr)(v4 ? 68 : 546)),
                        Make(CondRemotePort, TypeUint16, (IntPtr)(v4 ? 67 : 547)));
                    added += 2;

                    foreach (string program in programs)
                    {
                        IntPtr appId;
                        Check(FwpmGetAppIdFromFileName0(program, out appId), "identifying " + program);
                        try
                        {
                            Add(engine, rules, "allow a program", layer, ActionPermit, 14, Make(CondApp, TypeByteBlob, appId));
                            added++;
                        }
                        finally { FwpmFreeMemory0(ref appId); }
                    }

                    foreach (ulong adapter in adapters)
                    {
                        Add(engine, rules, "allow the tunnel adapter", layer, ActionPermit, 14,
                            Make(CondLocalInterface, TypeUint64, rules.Bytes(BitConverter.GetBytes(adapter))));
                        added++;
                    }

                    if (blockDns)
                    {
                        // Two conditions on the same field mean "either".
                        Add(engine, rules, "no DNS outside the tunnel", layer, ActionBlock, 13,
                            Make(CondRemotePort, TypeUint16, (IntPtr)53), Make(CondRemotePort, TypeUint16, (IntPtr)853));
                        added++;
                    }

                    foreach (string range in ranges)
                    {
                        IPAddress address; int bits;
                        ParseRange(range, out address, out bits);
                        if ((address.AddressFamily == AddressFamily.InterNetwork) != v4) continue;
                        byte[] raw = address.GetAddressBytes();
                        Condition condition;
                        if (v4)
                        {
                            uint host = ((uint)raw[0] << 24) | ((uint)raw[1] << 16) | ((uint)raw[2] << 8) | raw[3];
                            uint mask = bits == 32 ? 0xFFFFFFFF : ~(0xFFFFFFFFu >> bits);
                            var pair = new byte[8];
                            BitConverter.GetBytes(host & mask).CopyTo(pair, 0);
                            BitConverter.GetBytes(mask).CopyTo(pair, 4);
                            condition = Make(CondRemoteAddress, TypeV4Mask, rules.Bytes(pair));
                        }
                        else
                        {
                            var pair = new byte[17];
                            raw.CopyTo(pair, 0);
                            pair[16] = (byte)bits;
                            condition = Make(CondRemoteAddress, TypeV6Mask, rules.Bytes(pair));
                        }
                        Add(engine, rules, "allow " + range, layer, ActionPermit, 12, condition);
                        added++;
                    }

                    Add(engine, rules, "block everything else", layer, ActionBlock, 1);
                    added++;
                }
                Check(FwpmTransactionCommit0(engine), "saving the change");
                done = true;
                return added;
            }
            finally { if (!done) FwpmTransactionAbort0(engine); }
        }
    }
}
