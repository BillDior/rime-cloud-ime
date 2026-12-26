// SPDX-License-Identifier: GPL-3.0-or-later
// Build only with --tests. The release entry point never accepts a target path.
using System;
using System.IO;

internal static class TestSetup {
    static int Main(string[] args) {
        string root = args[0], server = Path.Combine(root, "WeaselServer.exe");
        Setup.Verify(root, false);
        Setup.Apply(root, false);
        Setup.Verify(root, true);
        if (!File.Exists(server)) return 1;
        try {
            Setup.Apply(root, false);
            return 2;
        } catch (InvalidOperationException) {}
        Setup.Apply(root, true);
        Setup.Verify(root, false);
        return 0;
    }
}
