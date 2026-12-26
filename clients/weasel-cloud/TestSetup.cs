// SPDX-License-Identifier: GPL-3.0-or-later
// Build only with --tests. The release entry point never accepts a target path.
using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;

internal static class TestSetup {
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern IntPtr FindWindow(string className, string title);

    static void StartAndStop(string server) {
        Setup.RestartIfStopped(server);
        for (int i = 0; i < 200 && FindWindow("WeaselIPCWindow_1.0", null) == IntPtr.Zero; i++)
            Thread.Sleep(100);
        // A stale path must never let the installer close the wrong server.
        try {
            Setup.StopForUpdate(Path.Combine(Path.GetDirectoryName(server), "unrelated.exe"));
            throw new Exception("wrong target accepted");
        } catch (InvalidOperationException) {}
        if (!Setup.StopForUpdate(server)) throw new Exception("server was not running");
    }

    static int Main(string[] args) {
        string root = args[0], server = Path.Combine(root, "WeaselServer.exe");
        bool live = args.Length == 2 && args[1] == "live";
        Setup.Verify(root, false);
        if (live) StartAndStop(server);
        if (Setup.StopForUpdate(server)) return 3;
        Setup.Apply(root, false);
        Setup.Verify(root, true);
        if (!File.Exists(server)) return 1;
        try {
            Setup.Apply(root, false);
            return 2;
        } catch (InvalidOperationException) {}
        if (live) StartAndStop(server);
        Setup.Apply(root, true);
        Setup.Verify(root, false);
        if (live) StartAndStop(server);
        return 0;
    }
}
