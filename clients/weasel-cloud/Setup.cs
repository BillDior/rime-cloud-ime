// SPDX-License-Identifier: GPL-3.0-or-later
// One-shot upgrade for the official x64 release. No launcher or background task is installed.
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Windows.Forms;
using Microsoft.Win32;
using Microsoft.Win32.SafeHandles;

internal static class Setup {
    const string Caption = "小狼毫 0.18.0 · 云词库集成版 1.0.1";
    const string Server = "WeaselServer.exe";
    const string Original = "WeaselServer.official-0.18.0.bak";
    const string Stock = "EED64F58B5D194C0154AA5D1D1F303C01B35711E7CA990FF3F64DCEC23E1DE07";

    static string Hash(Stream data) {
        using (var sha = SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(data)).Replace("-", "");
    }
    static string Hash(string path) {
        using (var stream = File.OpenRead(path)) return Hash(stream);
    }
    static Stream Payload() {
        return Assembly.GetExecutingAssembly().GetManifestResourceStream(Server);
    }
    static string Patched() {
        using (var stream = Payload()) return Hash(stream);
    }
    static void Check(bool ok, string error) {
        if (!ok) throw new InvalidOperationException(error);
    }
    static string FindRoot() {
        foreach (RegistryView view in new[] { RegistryView.Registry64, RegistryView.Registry32 }) {
            using (var machine = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, view))
            using (var key = machine.OpenSubKey(@"SOFTWARE\Rime\Weasel")) {
                if (key == null) continue;
                foreach (string name in new[] { "WeaselRoot", "InstallDir" }) {
                    string value = key.GetValue(name) as string;
                    if (String.IsNullOrEmpty(value) || !Path.IsPathRooted(value)) continue;
                    foreach (string root in new[] { value, Path.Combine(value, "weasel-0.18.0") })
                        if (File.Exists(Path.Combine(root, Server))) return Path.GetFullPath(root);
                }
            }
        }
        throw new InvalidOperationException("没有找到小狼毫。请先安装官方 Windows x64 小狼毫 0.18.0。");
    }
    static void VerifyFile(string path, string expected) {
        Check(File.Exists(path) && (File.GetAttributes(path) & FileAttributes.ReparsePoint) == 0 &&
              Hash(path) == expected, "版本或文件校验不匹配，已停止。需要官方 x64 小狼毫 0.18.0。\n" + path);
    }
    internal static void Verify(string root, bool restore) {
        for (var dir = new DirectoryInfo(root); dir != null; dir = dir.Parent)
            Check((dir.Attributes & FileAttributes.ReparsePoint) == 0, "不支持链接目录。");
        VerifyFile(Path.Combine(root, "WeaselDeployer.exe"),
                   "BC88838061634EEEB2C4CEB483D30288A1A3B4195DB8415DC2D6440CA9B5B74B");
        VerifyFile(Path.Combine(root, "rime.dll"),
                   "61F5793A3DFFD532B06CD9AEF4DB0314C4ABCBF75D007E4B4DA813BD910C7E62");
        VerifyFile(Path.Combine(root, "WinSparkle.dll"),
                   "950BF1E8DA1863DAB2AB7FCC05AB253909729473476CB9B4411A5A58A518052B");
        VerifyFile(Path.Combine(root, Server), restore ? Patched() : Stock);
        string backup = Path.Combine(root, Original);
        if (restore) VerifyFile(backup, Stock);
        else Check(!File.Exists(backup), "发现旧备份，已停止，避免覆盖。");
    }
    internal static void Apply(string root, bool restore) {
        Verify(root, restore);
        string target = Path.Combine(root, Server), backup = Path.Combine(root, Original);
        if (restore) {
            File.Replace(backup, target, null);
            VerifyFile(target, Stock);
            return;
        }
        string tmp = Path.Combine(root, "Weasel-" + Guid.NewGuid().ToString("N") + ".tmp");
        try {
            using (var data = Payload())
            using (var dest = new FileStream(tmp, FileMode.CreateNew, FileAccess.Write)) {
                data.CopyTo(dest);
                dest.Flush(true);
            }
            VerifyFile(tmp, Patched());
            File.Replace(tmp, target, backup);
            VerifyFile(target, Patched());
            VerifyFile(backup, Stock);
        } finally {
            if (File.Exists(tmp)) File.Delete(tmp);
        }
    }

    static bool Elevated() {
        return new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator);
    }
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern IntPtr FindWindow(string className, string title);
    [DllImport("user32.dll")]
    static extern uint GetWindowThreadProcessId(IntPtr window, out int pid);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern bool PostMessage(IntPtr window, uint message, IntPtr wParam, IntPtr lParam);
    [DllImport("kernel32.dll")]
    static extern SafeWaitHandle OpenProcess(uint rights, bool inherit, int pid);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    static extern bool QueryFullProcessImageName(SafeWaitHandle process, uint flags,
                                                 StringBuilder name, ref int length);
    [DllImport("kernel32.dll")]
    static extern uint WaitForSingleObject(SafeWaitHandle process, uint timeout);

    // Name-only snapshots also catch another session or a server restarting during UAC.
    static int[] ServerIds() {
        var processes = Process.GetProcessesByName("WeaselServer");
        try {
            return Array.ConvertAll(processes, p => p.Id);
        } finally {
            foreach (var p in processes) p.Dispose();
        }
    }

    internal static bool StopForUpdate(string target) {
        const string busy = "小狼毫正在启动或退出，或另一个用户也在使用。请先从托盘退出小狼毫，再重试。";
        int[] ids = ServerIds();
        if (ids.Length == 0) return false;
        var window = FindWindow("WeaselIPCWindow_1.0", null);
        int pid;
        Check(GetWindowThreadProcessId(window, out pid) != 0 && ids.Length == 1 && ids[0] == pid, busy);
        // Resolve the image once while it is running. Never enumerate modules during teardown.
        const uint QueryLimitedInformation = 0x1000, Synchronize = 0x100000;
        using (var handle = OpenProcess(QueryLimitedInformation | Synchronize, false, pid)) {
            int capacity = 32768;
            var image = new StringBuilder(capacity);
            Check(!handle.IsInvalid && QueryFullProcessImageName(handle, 0, image, ref capacity),
                  "无法确认小狼毫的安装位置。请先从托盘退出小狼毫，再重试。");
            Check(String.Equals(image.ToString(), target, StringComparison.OrdinalIgnoreCase),
                  "正在运行的是另一份小狼毫。请先从托盘退出，再重试。");
            // Weasel's WM_CLOSE handler calls the same Stop() as its tray Quit command.
            int owner;
            Check(GetWindowThreadProcessId(window, out owner) != 0 && owner == pid &&
                  PostMessage(window, 0x0010, IntPtr.Zero, IntPtr.Zero), busy);
            Check(WaitForSingleObject(handle, 15000) == 0,
                  "小狼毫尚未正常退出。请等待当前输入或同步结束，再重试。");
        }
        Check(ServerIds().Length == 0, busy);
        return true;
    }

    internal static void RestartIfStopped(string path) {
        if (ServerIds().Length != 0 || !File.Exists(path)) return;
        string hash = Hash(path);
        Check(hash == Patched() || hash == Stock, "程序文件校验失败，未自动启动小狼毫。");
        Process.Start(new ProcessStartInfo(path) {
            UseShellExecute = false, WorkingDirectory = Path.GetDirectoryName(path)
        }).Dispose();
    }
    [STAThread]
    static int Main(string[] args) {
        Application.EnableVisualStyles();
        try {
            string root = FindRoot(), target = Path.Combine(root, Server);
            bool restore = Hash(target) == Patched();
            Verify(root, restore);
            // The elevated worker independently checks HKLM and every file. No paths come from its caller.
            if (args.Length != 0) {
                Check(args.Length == 1 && args[0] == (restore ? "/restore" : "/upgrade") &&
                      Elevated() && ServerIds().Length == 0, "安装条件已变化，请重试。");
                Apply(root, restore);
                return 0;
            }
            string info = restore ?
                "还原官方小狼毫？请先在云词库设置中关闭自动同步。词库和配对凭据会保留。" :
                "将为小狼毫托盘添加云词库设置和立即同步。仅更新 WeaselServer.exe，保留原文件以便还原。\n" +
                "请先完成当前输入并停用旧同步任务。不会修改输入方案或词库。\n再次运行本程序可恢复官方版。";
            if (MessageBox.Show(info + "\n\n" + root + "\n\n继续操作？", Caption,
                MessageBoxButtons.OKCancel, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2) != DialogResult.OK)
                return 0;
            bool active = StopForUpdate(target);
            try {
                if (Elevated()) Apply(root, restore);
                else using (var worker = Process.Start(new ProcessStartInfo(
                           Application.ExecutablePath, restore ? "/restore" : "/upgrade") {
                           UseShellExecute = true, Verb = "runas"
                       })) {
                    worker.WaitForExit();
                    if (worker.ExitCode != 0) return 1;
                }
                VerifyFile(target, restore ? Stock : Patched());
            } finally {
                if (!Elevated() && active) RestartIfStopped(target);
            }
            string result = restore ? "已还原官方版。" : "已安装。右键小狼毫托盘图标，选择「云词库设置」。";
            if (!active || Elevated()) result += "\n请用普通用户从开始菜单启动小狼毫。";
            MessageBox.Show(result, Caption);
            return 0;
        } catch (Exception e) {
            MessageBox.Show(e.Message, Caption, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return 1;
        }
    }
}
