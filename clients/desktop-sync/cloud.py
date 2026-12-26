"""Desktop entry point, shared by the settings panel, shortcuts and scheduled job."""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
import re
import subprocess
import sys

import local_state as local
from native_rime import Native, idle_seconds, installation, installed_engine, user_dir
from rime_cloud import Client, CloudError, Profile, fingerprint, synchronize
from schedule import schedule, windows_action


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def description(state):
    if not state:
        return "尚未配置。键盘可离线使用。"
    result = [state["profile"]["url"], "设备指纹  " + state["fingerprint"],
              "自动同步  " + ("每 30 分钟，空闲时执行" if state.get("automatic") else "关闭")]
    if state.get("last"):
        result.append("上次回执  " + state["last"])
    if state.get("status"):
        result.append(state["status"])
    return "\n".join(result)


def request_pair(client, state):
    if client.pair(state["device"]):
        return "设备已获授权，可以立即同步。"
    return "请在管理页核对四组指纹并允许同步，然后点击立即同步。申请 30 分钟内有效。"


def operation(action, profile=None):
    folder = local.state_dir()
    with local.exclusive(folder):
        state = local.load(folder)
        if action == "status":
            return description(state)
        if action == "tick" and (not state.get("automatic") or idle_seconds() < 60):
            return "自动同步未开启或电脑正在使用。"
        if action == "links" and sys.platform == "win32":
            windows_action("links")
            return "已在开始菜单的「云词输入法」中创建设置和立即同步入口。"
        store = local.WindowsStore(folder) if sys.platform == "win32" else local.MacStore()
        if action == "setup":
            device, _ = installation(user_dir())
            state = local.configure(folder, profile, device, store)
        if not state:
            raise CloudError("请先导入服务器配置。")
        if action in ("on", "off"):
            if action == "on" and not state.get("last"):
                raise CloudError("请先完成一次手动同步，核对回执。")
            if action == "off":
                state["automatic"] = False
                local.save(folder, state)
            schedule(action == "on")
            state["automatic"] = action == "on"
            local.save(folder, state)
            return description(state)
        if action == "disconnect":
            if state.get("automatic"):
                schedule(False)
            store.delete(state["account"])
            (folder / "state.json").unlink()
            return "本机已断开。请在原服务器管理页撤销旧设备授权。"
        try:
            root = user_dir()
            device, _ = installation(root)
            if device != state["device"]:
                raise CloudError("安装 ID 已改变，已停止上传。请先断开并重新配对。")
            key = store.get(state["account"])
            server = Profile.parse(state["profile"])
            if (not re.fullmatch("[a-f0-9]{64}", key) or fingerprint(key) != state["fingerprint"]
                    or local.account_id(server, device, key) != state["account"]):
                raise CloudError("设备凭据与当前配置不符。")
            client = Client(server, key)
            if action in ("setup", "pair"):
                state["status"] = request_pair(client, state)
            elif action in ("sync", "tick"):
                native = Native(root, installed_engine(), mac=sys.platform == "darwin",
                                automatic=action == "tick")
                receipt = synchronize(client, native, state.get("base", ""), state.get("peers_digest", ""))
                state.update(receipt)
                state["last"] = now() + ("  已同步 · 有效词条 %d 条" % receipt["count"]
                                         if receipt["saved"] else "  已连接，尚无学习词")
                state["status"] = ""
            else:
                raise CloudError("不支持此操作。")
        except (CloudError, OSError, ValueError, subprocess.SubprocessError) as exc:
            reason = str(exc) if isinstance(exc, CloudError) else "本地文件、设备凭据或输入法不可用。"
            state["status"] = now() + "  " + reason
            local.save(folder, state)
            raise CloudError(reason + "\n设备指纹  " + state["fingerprint"]) from None
        local.save(folder, state)
        return description(state)


def run(action, profile=None):
    try:
        return 0, operation(action, profile)
    except CloudError as exc:
        return 1, str(exc)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return 1, "无法完成操作。请检查本机配置、登录用户和系统任务权限。"


def panel():
    import queue
    import threading
    import tkinter as tk
    from tkinter import filedialog, messagebox, simpledialog, ttk

    root = tk.Tk()
    root.title("云词输入法 · 同步设置")
    root.resizable(False, False)
    body = ttk.Frame(root, padding=20)
    body.pack(fill="both", expand=True)
    ttk.Label(body, text="个人云词库", font=("", 16, "bold")).pack(anchor="w")
    ttk.Label(body, text="只同步 my_rime_ice 学习词和服务器自维护词。快捷短语、联系人文件和键盘配置不会上传。",
              wraplength=475, padding=(0, 8)).pack(anchor="w")
    status = tk.StringVar(value=run("status")[1])
    ttk.Label(body, textvariable=status, wraplength=480, justify="left", padding=10,
              relief="groove").pack(fill="x", pady=8)
    controls = []
    results = queue.Queue()

    def submit(action, profile=None):
        for button in controls:
            button.state(["disabled"])
        status.set("处理中，请稍候…")
        root.protocol("WM_DELETE_WINDOW", lambda: None)

        def finish():
            if results.empty():
                root.after(100, finish)
                return
            code, message = results.get()
            root.protocol("WM_DELETE_WINDOW", root.destroy)
            for button in controls:
                button.state(["!disabled"])
            status.set(run("status")[1])
            if code:
                messagebox.showerror("操作未完成", message)
            elif action in ("links", "disconnect"):
                messagebox.showinfo("云词库", message)

        def worker():
            try:
                results.put(run(action, profile))
            except Exception:
                results.put((1, "操作未完成，请检查输入法及系统设置。"))

        threading.Thread(target=worker).start()
        root.after(100, finish)

    def setup(use_file):
        try:
            if use_file:
                path = filedialog.askopenfilename(title="选择手机端使用的 rime-cloud.json",
                                                  filetypes=[("JSON", "*.json")])
                if not path:
                    return
                profile = Profile.parse(local.read_json(Path(path)))
            else:
                url = simpledialog.askstring("词库服务器", "使用系统受信任证书的 HTTPS 地址")
                if not url:
                    return
                profile = Profile.parse({"url": url.strip()})
        except (OSError, CloudError):
            messagebox.showerror("配置无效", "请选择可信的手机配置或填写有效的 HTTPS 地址。")
            return
        trust = "配置文件中的证书" if profile.certificate else "系统受信任的证书"
        if messagebox.askokcancel("确认服务器", f"{profile.url}\n{trust}\n\n"
                                  "配对只提交设备标识。授权并同步后，服务器可读取本机学习词和已合并的词条。继续申请配对？"):
            submit("setup", profile)

    def add_row(*items):
        row = ttk.Frame(body)
        row.pack(fill="x")
        for text, command in items:
            button = ttk.Button(row, text=text, command=command, padding=6)
            button.pack(side="left", expand=True, fill="x", padx=2, pady=3)
            controls.append(button)

    def enable():
        if messagebox.askokcancel("开启空闲同步", "请先停用其他云词库同步任务，避免同时操作同一个词库。\n"
                                   "登录后每 30 分钟检查一次，空闲满 60 秒才同步。"):
            submit("on")

    def disconnect():
        if messagebox.askokcancel("断开服务器", "将停用本工具的自动任务并移除本机凭据。已合并的词仍保留在本机，"
                                   "更换服务器后可能上传到新服务器。继续？"):
            submit("disconnect")

    add_row(("导入配置…", lambda: setup(True)), ("填写 HTTPS 地址…", lambda: setup(False)))
    add_row(("重新申请配对", lambda: submit("pair")), ("立即同步", lambda: submit("sync")))
    add_row(("开启自动同步", enable), ("关闭自动同步", lambda: submit("off")))
    if sys.platform == "win32":
        add_row(("添加到开始菜单", lambda: submit("links")), ("断开服务器", disconnect))
    else:
        add_row(("断开服务器", disconnect))
    root.mainloop()


def main():
    parser = argparse.ArgumentParser(description="桌面 Rime 云词库")
    parser.add_argument("action", nargs="?", default="ui",
                        choices=["ui", "setup", "pair", "sync", "status", "on", "off", "disconnect", "links", "tick"])
    parser.add_argument("--profile", type=Path, help="setup 使用的 rime-cloud.json")
    parser.add_argument("--show", action="store_true", help="以弹窗显示结果")
    args = parser.parse_args()
    if args.action == "ui":
        panel()
        return 0
    profile = None
    if args.action == "setup":
        if not args.profile:
            parser.error("setup 需要 --profile")
        try:
            profile = Profile.parse(local.read_json(args.profile))
        except (OSError, CloudError):
            parser.error("无法读取服务器配置。")
    code, message = run(args.action, profile)
    if args.show:
        from tkinter import messagebox
        (messagebox.showerror if code else messagebox.showinfo)("云词库", message)
    elif sys.stdout is not None:
        print(message)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
