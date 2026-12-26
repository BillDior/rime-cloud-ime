"""User-initiated local handoff of the mobile voice credential."""
import ctypes
from ctypes import wintypes as wt
import os
from pathlib import Path
import subprocess
import sys
import tkinter as tk
from tkinter import messagebox

import segno

# pythonw is started with -I by the optional desktop shortcut.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from voice_keys import LABEL, helper_path, read_windows_key


def copy_local(root, value):
    """Suppress Windows clipboard history and sync. Never clear a later copy."""
    user = ctypes.WinDLL("user32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GlobalAlloc.argtypes = (wt.UINT, ctypes.c_size_t)
    kernel.GlobalAlloc.restype = wt.HANDLE
    kernel.GlobalLock.argtypes = (wt.HANDLE,)
    kernel.GlobalLock.restype = ctypes.c_void_p
    kernel.GlobalUnlock.argtypes = (wt.HANDLE,)
    kernel.GlobalFree.argtypes = (wt.HANDLE,)
    user.OpenClipboard.argtypes = (wt.HWND,)
    user.SetClipboardData.argtypes = (wt.UINT, wt.HANDLE)
    user.SetClipboardData.restype = wt.HANDLE
    user.RegisterClipboardFormatW.argtypes = (wt.LPCWSTR,)
    user.GetClipboardSequenceNumber.restype = wt.DWORD

    def write(fmt, data):
        block = kernel.GlobalAlloc(0x0042, ctypes.sizeof(data))
        if not block:
            raise OSError
        try:
            address = kernel.GlobalLock(block)
            if not address:
                raise OSError
            ctypes.memmove(address, ctypes.addressof(data), ctypes.sizeof(data))
            kernel.GlobalUnlock(block)
            if not user.SetClipboardData(fmt, block):
                raise OSError
        except Exception:
            kernel.GlobalFree(block)
            raise

    hwnd = root.winfo_id()
    if not user.OpenClipboard(hwnd):
        return 1
    try:
        if not user.EmptyClipboard():
            return 1
        for name in ("ExcludeClipboardContentFromMonitorProcessing",
                     "CanIncludeInClipboardHistory", "CanUploadToCloudClipboard"):
            fmt = user.RegisterClipboardFormatW(name)
            if not fmt:
                return 1
            write(fmt, wt.DWORD(0))
        write(13, ctypes.create_unicode_buffer(value))  # CF_UNICODETEXT
        original = user.GetClipboardSequenceNumber()
    finally:
        user.CloseClipboard()

    def clear():
        if user.GetClipboardSequenceNumber() == original:
            if not user.OpenClipboard(hwnd):
                root.after(300, clear)
                return
            try:
                if user.GetClipboardSequenceNumber() == original:
                    user.EmptyClipboard()
            finally:
                user.CloseClipboard()
        root.destroy()

    root.title("同文语音")
    root.resizable(False, False)
    tk.Label(root, text="密钥已复制到本机。\n60 秒后自动清除，期间复制的新内容会保留。",
             font=("Microsoft YaHei UI", 11), padx=22, pady=18).pack()
    tk.Button(root, text="立即清除", command=clear, width=14).pack(pady=(0, 16))
    root.protocol("WM_DELETE_WINDOW", clear)
    root.after(60000, clear)
    root.deiconify()
    root.mainloop()
    return 0


def paint(canvas, value):
    code = segno.make_qr(value, error="M", mode="byte")
    n = len(code.matrix)
    unit = max(3, 320 // (n + 8))
    width = unit * (n + 8)
    canvas.configure(width=width, height=width, background="white", highlightthickness=0)
    for y, row in enumerate(code.matrix, start=4):
        for x, black in enumerate(row, start=4):
            if black:
                canvas.create_rectangle(x*unit, y*unit, (x+1)*unit, (y+1)*unit, fill="black", outline="")


def display(root, value):
    root.title("同文语音 · 手机密钥")
    root.configure(bg="white")
    root.resizable(False, False)
    tk.Label(root, text="用手机离线扫码，复制到 API Key", background="white",
             font=("Microsoft YaHei UI", 13, "bold")).pack(padx=20, pady=(20, 0))
    panel = tk.Canvas(root)
    panel.pack(padx=16)
    paint(panel, value)
    panel.after(60000, root.destroy)
    tk.Label(root, text="请勿截图或分享。窗口将在 60 秒后关闭。", background="white",
             font=("Microsoft YaHei UI", 10)).pack(pady=(0, 12))
    tk.Button(root, text="关闭", command=root.destroy, width=14).pack(pady=(0, 18))
    root.bind("<Escape>", lambda _: root.destroy())
    root.deiconify()
    root.lift()
    root.mainloop()


def main():
    value = os.environ.pop("T3_SECRET", None)
    root = tk.Tk()
    root.withdraw()
    if sys.argv[1:] in (["--scan"], ["--clipboard"]):
        if not value:
            return 1
        if sys.argv[1] == "--clipboard":
            return copy_local(root, value)
        display(root, value)
        return 0
    copy = sys.argv[1:] == ["--copy"]
    if sys.argv[1:] == ["--choose"]:
        choice = []
        root.title("同文语音 · 取用 API Key")
        root.resizable(False, False)
        tk.Label(root, text="同文语音密钥", font=("Microsoft YaHei UI", 13, "bold"),
                 padx=28, pady=14).pack()
        tk.Label(root, text="复制或扫码后，请把密钥填入「说点啥」的 API Key。\n"
                 "二维码和本次剪贴板内容会在 60 秒后清除。", font=("Microsoft YaHei UI", 10),
                 padx=28).pack()
        buttons = tk.Frame(root)
        buttons.pack(pady=18)
        def select(mode):
            choice.append(mode)
            root.quit()
        for label, mode in [("复制到本机", "copy"), ("手机扫码", "scan")]:
            tk.Button(buttons, text=label, width=15, command=lambda m=mode: select(m)).pack(side="left", padx=5)
        root.protocol("WM_DELETE_WINDOW", root.quit)
        root.after(300000, root.quit)
        root.deiconify()
        root.lift()
        root.mainloop()
        root.withdraw()
        if not choice:
            return 0
        copy = choice[0] == "copy"
    elif not copy and not messagebox.askokcancel("同文语音", "确认周围无人查看屏幕后，用手机扫描二维码。\n"
                                 "二维码仅在此窗口显示 60 秒。", parent=root):
        return 0
    vault = helper_path()
    if not vault:
        value = read_windows_key()
        if not value:
            messagebox.showerror("同文语音", "请先在本机登记密钥。", parent=root)
            return 1
        if copy:
            return copy_local(root, value)
        display(root, value)
        return 0
    process = subprocess.run([str(vault), "with", LABEL, "--", sys.executable,
                              "-I", "-B", str(Path(__file__).resolve()), "--clipboard" if copy else "--scan"],
                             creationflags=subprocess.CREATE_NO_WINDOW,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if process.returncode:
        messagebox.showerror("同文语音", "无法打开密钥，请检查本机凭据库中的 qwen-asr。", parent=root)
    return process.returncode


if __name__ == "__main__":
    sys.exit(main())
