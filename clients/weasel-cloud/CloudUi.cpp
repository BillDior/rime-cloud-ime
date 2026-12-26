// SPDX-License-Identifier: GPL-3.0-or-later
#define NOMINMAX
#include "CloudSync.h"
#include "CloudResource.h"
#include <windows.h>
#include <commdlg.h>
#include <winrt/base.h>
#include <atomic>
#include <memory>
#include <thread>

std::filesystem::path WeaselUserDataPath();

namespace weasel_cloud {
namespace {
constexpr UINT Done = WM_APP + 62;
constexpr wchar_t Title[] = L"小狼毫 · 云词库";
std::atomic_bool open{false}, syncing{false};
std::atomic<HWND> panel{nullptr};
UINT_PTR timer = 0;

void message(HWND hwnd, const Result& result) {
  MessageBoxW(hwnd, result.text.c_str(), Title, result.ok ? MB_ICONINFORMATION : MB_ICONWARNING);
}

Result worker(Action action, const std::string& input = {}) {
  try {
    winrt::init_apartment(winrt::apartment_type::multi_threaded);
    wchar_t name[MAX_PATH];
    auto n = GetModuleFileNameW(nullptr, name, MAX_PATH);
    if (n && n < MAX_PATH) {
      auto exe = std::filesystem::path(name).parent_path() / L"WeaselDeployer.exe";
      auto result = Run(action, WeaselUserDataPath(), exe, input);
      winrt::uninit_apartment();
      return result;
    }
  } catch (...) {}
  return {false, L"无法启动云词库，请检查安装。"};
}

void setBusy(HWND hwnd, bool value) {
  SetWindowLongPtrW(hwnd, DWLP_USER, value);
  for (int id = IDC_CLOUD_IMPORT; id <= IDC_CLOUD_CONNECT; ++id)
    EnableWindow(GetDlgItem(hwnd, id), !value);
  EnableWindow(GetDlgItem(hwnd, IDCANCEL), !value);
}

void submit(HWND hwnd, Action action, std::string input = {}) {
  setBusy(hwnd, true);
  SetDlgItemTextW(hwnd, IDC_CLOUD_STATUS, L"正在处理，请稍候…");
  try {
    std::thread([hwnd, action, input = std::move(input)] {
      auto result = std::make_unique<Result>(worker(action, input));
      if (PostMessageW(hwnd, Done, 0, reinterpret_cast<LPARAM>(result.get())))
        result.release();
    }).detach();
  } catch (...) {
    setBusy(hwnd, false);
    SetDlgItemTextW(hwnd, IDC_CLOUD_STATUS, L"暂时无法启动同步。");
  }
}

bool confirm(HWND hwnd, const wchar_t* text) {
  return MessageBoxW(hwnd, text, Title, MB_OKCANCEL | MB_ICONQUESTION | MB_DEFBUTTON2) == IDOK;
}

void configure(HWND hwnd, bool from_file) {
  try {
    std::string profile;
    if (from_file) {
      wchar_t path[MAX_PATH]{};
      OPENFILENAMEW dialog{sizeof(dialog)};
      dialog.hwndOwner = hwnd;
      dialog.lpstrFilter = L"词库配置 (*.json)\0*.json\0";
      dialog.lpstrFile = path;
      dialog.nMaxFile = MAX_PATH;
      dialog.lpstrTitle = L"选择手机端使用的 rime-cloud.json";
      dialog.Flags = OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR;
      if (!GetOpenFileNameW(&dialog)) return;
      profile = ReadProfile(path);
    } else {
      wchar_t value[512]{};
      GetDlgItemTextW(hwnd, IDC_CLOUD_URL, value, ARRAYSIZE(value));
      std::wstring url(value);
      if (url.find_first_of(L"\"\\ \t\r\n") != std::wstring::npos) throw L"服务器地址格式无效。";
      profile = "{\"url\":\"" + winrt::to_string(url) + "\"}";
    }
    if (confirm(hwnd, Preview(profile).c_str())) submit(hwnd, Action::Configure, profile);
  } catch (...) {
    message(hwnd, {false, L"请选择可信的服务器配置文件，或输入有效的 HTTPS 地址。"});
  }
}

INT_PTR CALLBACK dialogProc(HWND hwnd, UINT msg, WPARAM w, LPARAM l) {
  switch (msg) {
    case WM_INITDIALOG:
      panel = hwnd;
      SetDlgItemTextW(hwnd, IDC_CLOUD_URL, L"https://");
      SendDlgItemMessageW(hwnd, IDC_CLOUD_URL, EM_SETLIMITTEXT, 510, 0);
      submit(hwnd, Action::Status);
      return TRUE;
    case Done: {
      std::unique_ptr<Result> result(reinterpret_cast<Result*>(l));
      setBusy(hwnd, false);
      SetDlgItemTextW(hwnd, IDC_CLOUD_STATUS, result->text.c_str());
      if (!result->ok) MessageBeep(MB_ICONWARNING);
      return TRUE;
    }
    case WM_CLOSE:
      if (!GetWindowLongPtrW(hwnd, DWLP_USER)) EndDialog(hwnd, 0);
      return TRUE;
    case WM_COMMAND:
      if (GetWindowLongPtrW(hwnd, DWLP_USER)) return TRUE;
      switch (LOWORD(w)) {
        case IDCANCEL: EndDialog(hwnd, 0); break;
        case IDC_CLOUD_IMPORT: configure(hwnd, true); break;
        case IDC_CLOUD_CONNECT: configure(hwnd, false); break;
        case IDC_CLOUD_PAIR: submit(hwnd, Action::Pair); break;
        case IDC_CLOUD_SYNC: submit(hwnd, Action::Sync); break;
        case IDC_CLOUD_ON:
          if (confirm(hwnd, L"请先停用旧同步任务。小狼毫运行时每 30 分钟检查一次，空闲满 60 秒同步。是否开启？"))
            submit(hwnd, Action::Enable);
          break;
        case IDC_CLOUD_OFF: submit(hwnd, Action::Disable); break;
        case IDC_CLOUD_DISCONNECT:
          if (confirm(hwnd, L"移除本机凭据并关闭自动同步？已合并的词会保留，连接新服务器后可能被上传。"))
            submit(hwnd, Action::Disconnect);
          break;
        default: return FALSE;
      }
      return TRUE;
  }
  return FALSE;
}

bool launch(bool background) {
  if (syncing.exchange(true)) return true;
  try {
    std::thread([background] {
      auto result = worker(background ? Action::Tick : Action::Sync);
      if (!background) message(nullptr, result);
      syncing = false;
    }).detach();
    return true;
  } catch (...) {
    syncing = false;
    return false;
  }
}
}  // namespace

bool Settings() {
  if (open.exchange(true)) {
    if (auto existing = panel.load()) {
      ShowWindow(existing, SW_RESTORE);
      SetForegroundWindow(existing);
    }
    return true;
  }
  try {
    std::thread([] {
      try {
        winrt::init_apartment(winrt::apartment_type::single_threaded);
        DialogBoxParamW(GetModuleHandleW(nullptr), MAKEINTRESOURCEW(IDD_CLOUD),
                        nullptr, dialogProc, 0);
        winrt::uninit_apartment();
      } catch (...) {}
      panel = nullptr;
      open = false;
    }).detach();
    return true;
  } catch (...) {
    open = false;
    return false;
  }
}

bool Sync() { return launch(false); }

void StartTimer() {
  timer = SetTimer(nullptr, 0, 30 * 60 * 1000,
                   [](HWND, UINT, UINT_PTR, DWORD) { launch(true); });
}
void StopTimer() {
  if (timer) KillTimer(nullptr, timer);
  timer = 0;
}
}  // namespace weasel_cloud
