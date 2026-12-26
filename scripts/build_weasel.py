"""Build the x64 WeaselServer with cloud sync in the tray, from a clean upstream source."""
from pathlib import Path
import argparse
import os
import re
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
CLOUD = ROOT / "clients/weasel-cloud"
WEASEL_COMMIT = "4a21139c6cbd7157da36e404369e9ab596b931e6"  # rime/weasel 0.18.0
VERSION = "0.18.0"
PRODUCT = VERSION + ".0"
SETUP = f"WeaselCloud-{VERSION}-x64-Setup-1.0.1.exe"
PROJECTS = ["WeaselIPC", "WeaselIPCServer", "WeaselUI", "RimeWithWeasel", "WeaselServer"]
DEFINES = ["UNICODE", "_UNICODE", "NDEBUG", "WINDOWS", "MSVC", "VERSION_MAJOR=0",
           "VERSION_MINOR=18", "VERSION_PATCH=0", "PRODUCT_VERSION=" + PRODUCT,
           "BOOST_ALL_NO_LIB", "BOOST_USE_WINAPI_VERSION=0x0603"]
LIBS = ("advapi32 atls comctl32 comdlg32 d2d1 d3d11 dcomp dwmapi dwrite dxgi gdi32 imm32 kernel32 "
        "ole32 oleaut32 shell32 shcore shlwapi user32 usp10 uuid version windowscodecs winsparkle").split()


def once(source, marker, replacement):
    if source.count(marker) != 1:
        raise ValueError("Unexpected upstream source, expected Weasel " + WEASEL_COMMIT)
    return source.replace(marker, replacement)


def integrate(source, dest):
    """Patch only the server sources. The original local sync entry stays intact."""
    app = (source / "WeaselServerApp.cpp").read_text(encoding="utf-8-sig")
    app = once(app, '#include "stdafx.h"',
               '#include "stdafx.h"\n#include "CloudSync.h"\n#include "CloudResource.h"')
    app = once(app, "  int ret = m_server.Run();",
               "  weasel_cloud::StartTimer();\n  int ret = m_server.Run();\n  weasel_cloud::StopTimer();")
    app = once(app, "  m_server.AddMenuHandler(ID_WEASELTRAY_QUIT,",
               "  m_server.AddMenuHandler(ID_WEASEL_CLOUD_SETTINGS, weasel_cloud::Settings);\n"
               "  m_server.AddMenuHandler(ID_WEASEL_CLOUD_SYNC, weasel_cloud::Sync);\n"
               "  m_server.AddMenuHandler(ID_WEASELTRAY_QUIT,")
    (dest / "WeaselServerApp.cpp").write_text(app, encoding="utf-8")
    rc = (source / "WeaselServer.rc").read_text(encoding="utf-16")
    rc = once(rc, '#include "afxres.h"', '#include <windows.h>\n#include "CloudResource.h"')
    labels = iter([("云词库设置(&L)…", "立即同步云词库(&Y)"),
                   ("雲詞庫設定(&L)…", "立即同步雲詞庫(&Y)"),
                   ("C&loud dictionary settings...", "S&ync cloud dictionary now")])

    def menu(match):
        settings, sync = next(labels)
        return (match.group() + f'\n        MENUITEM "{settings}", ID_WEASEL_CLOUD_SETTINGS'
                f'\n        MENUITEM "{sync}", ID_WEASEL_CLOUD_SYNC')

    rc, changed = re.subn(r"(?m)^.*\bID_WEASELTRAY_SYNC[ \t]*$", menu, rc)
    if changed != 3:
        raise ValueError("Unexpected tray menu layout")
    rc = rc.replace('VALUE "FileVersion", FILE_VERSION', f'VALUE "FileVersion", "{PRODUCT}"')
    rc = rc.replace('VALUE "FileDescription", "', 'VALUE "FileDescription", "Rime Cloud IME - ')
    (dest / "WeaselServer.rc").write_text(rc, encoding="utf-16")


def build(src, boost, rime, output, jobs, *, incremental=False):
    work = output / "obj"
    work.mkdir(parents=True, exist_ok=True)
    includes = [src / "include", src / "include/wtl", boost, rime / "include", CLOUD]
    # Several upstream logging macros embed __FILE__ in the executable.
    paths = [(src, "weasel"), (boost, "boost"), (rime, "librime"), (CLOUD, "cloud"), (work, "obj")]
    common = ["cl.exe", "/nologo", "/c", "/MT", "/std:c++17", "/EHsc", "/O2", "/Gy",
              "/experimental:deterministic", *(f"/pathmap:{src_path}={alias}" for src_path, alias in paths),
              "/bigobj", "/utf-8", f"/MP{jobs}", *(f"/D{x}" for x in DEFINES)]
    objects = []

    def compile_group(name, sources, extra=()):
        folder = work / name
        folder.mkdir(exist_ok=True)
        compile_files = []
        for source in sources:
            obj = folder / source.with_suffix(".obj").name
            objects.append(obj)
            if not incremental or not obj.exists() or obj.stat().st_mtime_ns < source.stat().st_mtime_ns:
                compile_files.append(source)
        if compile_files:
            subprocess.run([*common, *extra, *("/I" + str(p) for p in includes), *compile_files],
                           cwd=folder, check=True)

    serial = boost / "libs/serialization/src"
    compile_group("serialization", [p for p in serial.glob("*.cpp")
                                    if p.stem.startswith(("basic_", "text_", "archive_exception",
                                                          "extended_type_", "codecvt_", "utf8_", "void_cast"))
                                    and "xml" not in p.stem])
    thread = boost / "libs/thread/src"
    compile_group("thread", [thread / s for s in ("win32/thread.cpp", "win32/tss_pe.cpp",
                                                  "win32/thread_primitives.cpp", "future.cpp")],
                  ["/DBOOST_THREAD_BUILD_LIB"])
    for project in PROJECTS[:-1]:
        compile_group(project, [p for p in (src / project).glob("*.cpp") if p.name != "stdafx.cpp"],
                      ["/DINITGUID"] if project == "WeaselUI" else [])
    server = src / "WeaselServer"
    integrate(server, work)
    compile_group("server", [p for p in server.glob("*.cpp") if p.name not in ("WeaselServerApp.cpp", "stdafx.cpp")]
                  + [work / "WeaselServerApp.cpp"], ["/I" + str(server)])
    compile_group("cloud", [CLOUD / "CloudSync.cpp", CLOUD / "CloudUi.cpp"])
    for resource in (work / "WeaselServer.rc", CLOUD / "CloudUi.rc"):
        res = work / resource.with_suffix(".res").name
        subprocess.run(["rc.exe", "/nologo", *("/d" + x for x in DEFINES),
                        "/i", str(server), "/i", str(CLOUD), "/fo", res, resource], cwd=server, check=True)
        objects.append(res)
    subprocess.run(["link.exe", "/nologo", "/subsystem:windows", "/opt:ref", "/opt:icf", "/manifest:embed",
                    "/dynamicbase", "/nxcompat", "/out:" + str(output / "WeaselServer.exe"),
                    "/libpath:" + str(src / "lib64"), *objects, rime / "lib/rime.lib",
                    *(lib + ".lib" for lib in LIBS)], check=True, cwd=work)


def package(src, output, tests):
    csc = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    args = [csc, "/nologo", "/platform:x64", "/optimize+", "/codepage:65001", "/r:System.Windows.Forms.dll",
            "/resource:WeaselServer.exe,WeaselServer.exe"]
    subprocess.run([*args, "/target:winexe", "/out:" + SETUP, "/win32icon:" + str(src / "resource/weasel.ico"),
                    CLOUD / "Setup.cs"],
                   cwd=output, check=True)
    binary = (output / SETUP).read_bytes().lower()
    for path in (Path.home(), ROOT, src, output):
        for encoding in ("utf-8", "utf-16-le"):
            if str(path).encode(encoding).lower() in binary:
                raise RuntimeError("Installer contains a local build path")
    if tests:
        subprocess.run([*args, "/target:exe", "/main:TestSetup", "/out:TestSetup.exe",
                        CLOUD / "Setup.cs", CLOUD / "TestSetup.cs"],
                       cwd=output, check=True)
        subprocess.run(["cl.exe", "/nologo", "/EHsc", "/MT", "/std:c++17", "/utf-8", "/DUNICODE",
                        "/D_UNICODE", "/FeTestHost.exe", CLOUD / "TestHost.cpp", "obj/cloud/CloudSync.obj",
                        "user32.lib"], cwd=output, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--boost", type=Path, required=True)
    parser.add_argument("--rime", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "dist/weasel")
    parser.add_argument("--jobs", type=int, default=min(os.cpu_count() or 2, 6))
    parser.add_argument("--incremental", action="store_true", help="本地调试，发布时请全量构建")
    parser.add_argument("--tests", action="store_true", help="同时生成隔离测试程序，不随安装包分发")
    a = parser.parse_args()
    build(a.source.resolve(), a.boost.resolve(), a.rime.resolve(), a.output.resolve(),
          a.jobs, incremental=a.incremental)
    package(a.source.resolve(), a.output.resolve(), a.tests)
