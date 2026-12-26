// SPDX-License-Identifier: GPL-3.0-or-later
// Built into WeaselServer. Only WeaselDeployer touches the active LevelDB.
#define NOMINMAX
#include "CloudSync.h"
#include <windows.h>
#include <wincrypt.h>
#include <winrt/Windows.Data.Json.h>
#include <winrt/Windows.Foundation.Collections.h>
#include <winrt/Windows.Security.Cryptography.Certificates.h>
#include <winrt/Windows.Security.Cryptography.Core.h>
#include <winrt/Windows.Storage.Streams.h>
#include <winrt/Windows.Web.Http.Filters.h>
#include <winrt/Windows.Web.Http.Headers.h>
#include <chrono>
#include <fstream>
#include <map>
#include <regex>
#include <set>
#include <sstream>
#include <vector>

#pragma comment(lib, "crypt32.lib")
#pragma comment(lib, "windowsapp.lib")

namespace weasel_cloud {
namespace {
namespace fs = std::filesystem;
using namespace winrt;
using namespace Windows::Data::Json;
using namespace Windows::Security::Cryptography;
using namespace Windows::Storage::Streams;
using namespace Windows::Web::Http;
using namespace Windows::Web::Http::Filters;
using std::string;
using std::wstring;
constexpr size_t MiB = 1024 * 1024;
constexpr wchar_t Snapshot[] = L"my_rime_ice.userdb.txt";
constexpr char Restore[] = "rime-hub-restore";
constexpr char Managed[] = "rime-hub-managed";

void require(bool success, const wchar_t* message) {
  if (!success) throw message;
}

string bytes(const IBuffer& b) {
  return string(reinterpret_cast<const char*>(b.data()), b.Length());
}
IBuffer buffer(const string& s) {
  auto p = reinterpret_cast<const uint8_t*>(s.data());
  return CryptographicBuffer::CreateFromByteArray({p, p + s.size()});
}
string hex(const IBuffer& b) {
  auto s = to_string(CryptographicBuffer::EncodeToHexString(b));
  for (auto& c : s) if (c >= 'A' && c <= 'F') c += 'a' - 'A';
  return s;
}
string random_id() { return hex(CryptographicBuffer::GenerateRandom(32)); }
string hash(const string& s) {
  return hex(Core::HashAlgorithmProvider::OpenAlgorithm(L"SHA256").HashData(buffer(s)));
}
string fingerprint(const string& secret) {
  auto s = hash(secret).substr(0, 16);
  for (auto& c : s) if (c >= 'a' && c <= 'f') c -= 'a' - 'A';
  for (int i : {12, 8, 4}) s.insert(i, "-");
  return s;
}

string read(const fs::path& p, size_t limit, bool binary = false) {
  std::ifstream stream(p, std::ios::binary | std::ios::ate);
  auto n = stream.tellg();
  require(stream && n >= 0 && size_t(n) <= limit, L"文件无法读取或超过大小限制。");
  string data(size_t(n), '\0');
  stream.seekg(0);
  stream.read(data.data(), data.size());
  require(bool(stream), L"文件读取不完整。");
  if (!binary && data.compare(0, 3, "\xef\xbb\xbf") == 0) data.erase(0, 3);
  return data;
}
void write(const fs::path& p, const string& value) {
  auto tmp = p.parent_path() / (random_id() + ".tmp");
  try {
    std::ofstream out(tmp, std::ios::binary);
    out.write(value.data(), value.size());
    out.close();
    require(out && MoveFileExW(tmp.c_str(), p.c_str(), MOVEFILE_REPLACE_EXISTING |
                             MOVEFILE_WRITE_THROUGH), L"无法写入本机同步文件。");
  } catch (...) {
    std::error_code ignored;
    fs::remove(tmp, ignored);
    throw;
  }
}

string get(const JsonObject& obj, const wchar_t* key) {
  return to_string(obj.GetNamedString(key, L""));
}
void put(const JsonObject& obj, const wchar_t* key, const string& s) {
  obj.SetNamedValue(key, JsonValue::CreateStringValue(to_hstring(s)));
}
void flag(const JsonObject& obj, const wchar_t* key, bool value) {
  obj.SetNamedValue(key, JsonValue::CreateBooleanValue(value));
}
JsonObject parse(const string& data) {
  auto decoded = to_hstring(data);
  require(to_string(decoded) == data && data.find('\0') == string::npos, L"配置或回执编码错误。");
  return JsonObject::Parse(decoded);
}

struct Profile {
  string url, pem, pin;
  explicit Profile(const JsonObject& obj) {
    for (auto&& item : obj)
      require(item.Key() == L"url" || item.Key() == L"certificate",
              L"只接受服务器地址和公开证书。");
    url = to_string(obj.GetNamedString(L"url"));
    if (!url.empty() && url.back() == '/') url.pop_back();
    require(url.size() < 512 && std::regex_match(url, std::regex(
        R"(https://([a-zA-Z0-9.-]+|\[[a-fA-F0-9:]+\])(:[0-9]{1,5})?)")),
        L"请填写不含账号、路径和参数的 HTTPS 地址。");
    Windows::Foundation::Uri uri(to_hstring(url));
    require(!uri.Host().empty() && uri.Port() != 0, L"服务器地址无效。");
    if (obj.HasKey(L"certificate")) pem = to_string(obj.GetNamedString(L"certificate"));
    if (!pem.empty()) {
      string begin = "-----BEGIN CERTIFICATE-----", end = "-----END CERTIFICATE-----";
      pem.erase(pem.find_last_not_of(" \t\r\n") + 1);
      pem.erase(0, pem.find_first_not_of(" \t\r\n"));
      require(pem.find(begin) == 0 && pem.find(end) == pem.size() - end.size(),
              L"请选择只含一份服务器公开证书的 JSON。");
      auto encoded = pem.substr(begin.size(), pem.size() - begin.size() - end.size());
      pin = bytes(CryptographicBuffer::DecodeFromBase64String(to_hstring(encoded)));
      require(!pin.empty(), L"证书内容无效。");
    }
  }
  string account(const string& device, const string& secret) const {
    return hash(url + "\n" + pem + "\n" + device + "\n" + secret);
  }
};

struct Hub {
  const Profile& profile;
  string key;
  JsonObject post(const wchar_t* path, const JsonObject& body) const {
    HttpBaseProtocolFilter filter;
    filter.AllowAutoRedirect(false);
    filter.AllowUI(false);
    filter.CookieUsageBehavior(HttpCookieUsageBehavior::NoCookies);
    filter.AutomaticDecompression(false);
    if (!profile.pin.empty()) {
      // Allow only an unknown issuer, and only for the exact imported leaf.
      // The TLS callback runs before sending any HTTP credentials or body.
      using Certificates::ChainValidationResult;
      filter.ServerCustomValidationRequested(
          [pin = profile.pin](auto const&, auto const& event) noexcept {
            try {
              if (event.ServerCertificate() &&
                  bytes(event.ServerCertificate().GetCertificateBlob()) == pin)
                return;
            } catch (...) {}
            event.Reject();
          });
      filter.IgnorableServerCertificateErrors().Append(ChainValidationResult::Untrusted);
    }
    HttpClient client(filter);
    HttpRequestMessage request(HttpMethod::Post(),
        Windows::Foundation::Uri(to_hstring(profile.url) + path));
    request.Headers().Authorization(
        Headers::HttpCredentialsHeaderValue(L"Bearer", to_hstring(key)));
    request.Content(HttpStringContent(body.Stringify(), UnicodeEncoding::Utf8, L"application/json"));
    auto pending = client.SendRequestAsync(request, HttpCompletionOption::ResponseHeadersRead);
    using namespace std::chrono_literals;
    if (pending.wait_for(25s) == Windows::Foundation::AsyncStatus::Started) {
      pending.Cancel();
      throw L"服务器响应超时。";
    }
    auto response = pending.get();
    int code = int(response.StatusCode());
    if (code == 401 || code == 403) throw L"设备未授权或授权已撤销。";
    if (code == 409) throw L"安装 ID 已占用，请核对旧设备授权。";
    if (code == 413) throw L"词库超过服务端大小限制。";
    require(code == 200 || (code == 202 && wcscmp(path, L"/v1/pair") == 0),
            L"服务器拒绝了请求，请核对地址和授权。");
    auto stream = response.Content().ReadAsInputStreamAsync().get();
    string raw;
    auto deadline = GetTickCount64() + 30000;
    for (;;) {
      auto op = stream.ReadAsync(Buffer(65536), 65536, InputStreamOptions::Partial);
      if (GetTickCount64() > deadline || op.wait_for(20s) == Windows::Foundation::AsyncStatus::Started) {
        op.Cancel();
        throw L"读取词库超时。";
      }
      auto part = op.get();
      if (!part.Length()) break;
      raw += bytes(part);
      require(raw.size() <= 72 * MiB + 65536, L"回执过大。");
    }
    return parse(raw);
  }
};

bool validId(const string& id) {
  static const std::regex pattern("[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}");
  return std::regex_match(id, pattern);
}
struct Installation {
  string id;
  fs::path sync;
  explicit Installation(const fs::path& user) : sync(user / "sync") {
    std::istringstream lines(read(user / "installation.yaml", 65536));
    std::set<string> seen;
    for (string line; std::getline(lines, line);) {
      auto colon = line.find(':');
      auto name = line.substr(0, colon);
      if (name != "installation_id" && name != "sync_dir") continue;
      require(colon != string::npos && seen.insert(name).second, L"安装信息重复或格式错误。");
      string value = line.substr(colon + 1);
      value.erase(0, value.find_first_not_of(" \t"));
      if (!value.empty() && (value.front() == '"' || value.front() == '\'')) {
        auto end = value.rfind(value.front());
        require(end > 0, L"同步目录缺少引号。");
        if (value.front() == '"')
          value = to_string(JsonValue::Parse(to_hstring(value.substr(0, end + 1))).GetString());
        else
          value = value.substr(1, end - 1);
      } else {
        value = value.substr(0, value.find(" #"));
        value.erase(value.find_last_not_of(" \t\r") + 1);
      }
      if (name == "installation_id") id = value;
      else sync = fs::path(to_hstring(value).c_str());
    }
    require(validId(id) && id != Managed && id != Restore && sync.is_absolute(),
            L"请检查本机安装 ID 和绝对路径 sync_dir。");
  }
};

bool idle() {
  LASTINPUTINFO info{sizeof(info)};
  return GetLastInputInfo(&info) && DWORD(GetTickCount() - info.dwTime) >= 60000;
}
using Keys = std::set<string>;
int validate(const string& text, const string& device, Keys* keys = nullptr) {
  require(text.size() <= 4 * MiB && text.find('\0') == string::npos &&
          to_string(to_hstring(text)) == text, L"快照编码错误或超过 4 MiB。");
  std::istringstream rows(text);
  std::set<string> headers;
  int count = 0;
  for (string line; std::getline(rows, line);) {
    if (!line.empty() && line.back() == '\r') line.pop_back();
    require(line.find('\r') == string::npos, L"快照换行错误。");
    if (line.empty()) continue;
    if (line[0] == '#') {
      for (string name : {"#@/db_name", "#@/db_type", "#@/user_id"}) {
        if (line.find(name) != 0) continue;
        string expected = name == "#@/db_name" ? "my_rime_ice" :
                          name == "#@/db_type" ? "userdb" : device;
        require(line == name + "\t" + expected && headers.insert(name).second,
                L"快照包含异常词库或设备标识。");
      }
      continue;
    }
    auto a = line.find('\t'), b = line.find('\t', a + 1);
    require(a && a != string::npos && b != string::npos && b > a + 1 &&
            line.find('\t', b + 1) == string::npos, L"学习记录格式错误。");
    auto record = line.substr(b + 1);
    static const std::regex value(R"(\bc=(-?[0-9]{1,10})\b)");
    std::smatch match;
    require(record.size() < 1024 && std::regex_search(record, match, value), L"缺少有效词频。");
    if (std::stoll(match[1]) > 0) ++count;
    if (keys) {
      auto code = line.substr(0, a);
      code.erase(code.find_last_not_of(' ') + 1);
      require(!code.empty(), L"学习词拼音为空。");
      keys->insert(code + line.substr(a, b - a));
    }
  }
  require(headers.size() == 3, L"快照缺少 Rime 标识。");
  return count;
}

struct Dictionary {
  fs::path user, exe;
  Installation install;
  bool automatic;
  void command(const wstring& args) const {
    if (automatic) require(idle(), L"电脑正在使用，已推迟同步。");
    Installation now(user);
    require(now.id == install.id && now.sync == install.sync, L"安装信息已更改。");
    auto cmd = L"\"" + exe.wstring() + L"\" /dict " + args;
    STARTUPINFOW si{sizeof(si)};
    PROCESS_INFORMATION pi{};
    require(CreateProcessW(exe.c_str(), cmd.data(), nullptr, nullptr, FALSE, CREATE_NO_WINDOW,
                           nullptr, exe.parent_path().c_str(), &si, &pi), L"找不到小狼毫部署工具。");
    CloseHandle(pi.hThread);
    DWORD exit = 1;
    // Never terminate the deployer while it is writing to the active dictionary.
    WaitForSingleObject(pi.hProcess, INFINITE);
    GetExitCodeProcess(pi.hProcess, &exit);
    CloseHandle(pi.hProcess);
    require(exit == 0, L"小狼毫词库忙或合并失败，请稍后再试。");
  }
  string backup() const {
    if (!fs::is_directory(user / "my_rime_ice.userdb")) return {};
    auto path = install.sync / install.id / Snapshot;
    auto before = fs::exists(path) ? fs::last_write_time(path) : fs::file_time_type::min();
    command(L"backup my_rime_ice");
    require(fs::last_write_time(path) != before, L"未生成新的本机快照。");
    auto text = read(path, 4 * MiB);
    string out;
    for (size_t i = 0; i < text.size(); ++i) {
      if (text[i] == '\r' && i + 1 < text.size() && text[i + 1] == '\n') continue;
      out.push_back(text[i]);
    }
    validate(out, install.id);
    return out;
  }
  void restore(const string& data) const {
    auto file = fs::temp_directory_path() / (random_id() + ".userdb.txt");
    write(file, data);
    try {
      command(L"restore \"" + file.wstring() + L"\"");
    } catch (...) {
      std::error_code ignored;
      fs::remove(file, ignored);
      throw;
    }
    fs::remove(file);
  }
};

string exchange(const Hub& hub, const Dictionary& db, JsonObject& state) {
  const auto& id = db.install.id;
  auto text = db.backup();
  auto base = get(state, L"base");
  string seen = text.empty() || hash(text) != base ? "" : get(state, L"native_peers");
  for (int round = 0; round < 3; ++round) {
    JsonObject request;
    put(request, L"id", id);
    put(request, L"base", base);
    if (!text.empty()) put(request, L"snapshot", text);
    auto reply = hub.post(L"/v1/sync", request);
    auto next = to_string(reply.GetNamedString(L"base"));
    bool saved = reply.GetNamedBoolean(L"saved"), conflict = reply.GetNamedBoolean(L"merge");
    auto peers = reply.GetNamedObject(L"peers");
    require(peers.Size() <= 256 && conflict == peers.HasKey(to_hstring(Restore)) &&
            !(saved && conflict) && ((saved || conflict) ? std::regex_match(next, std::regex("[0-9a-f]{64}"))
                                                        : next.empty()), L"服务端回执不完整。");
    std::map<string, string> snapshots;
    string revision;
    size_t total = 0;
    for (auto&& item : peers) {
      auto peer = to_string(item.Key());
      string data = to_string(item.Value().GetString());
      total += data.size();
      require(total <= 12 * MiB && validId(peer) && peer != id, L"云端快照超限或标识无效。");
      validate(data, peer);
      snapshots.emplace(peer, std::move(data));
    }
    for (auto& [peer, data] : snapshots)
      if (peer != Restore) revision += peer + ":" + hash(data) + "\n";
    revision = hash(revision);
    if (!snapshots.empty() && (conflict || seen != revision)) {
      Keys required, present;
      if (!text.empty()) validate(text, id, &required);
      for (auto& [peer, data] : snapshots) {
        validate(data, peer, &required);
        db.restore(data);
      }
      string merged = db.backup();
      validate(merged, id, &present);
      for (auto& key : required) require(present.count(key) != 0, L"合并不完整，已停止后续上传。");
      seen = revision;
      if (conflict || merged != text) {
        text = std::move(merged);
        base = next;
        continue;
      }
    }
    if (!saved && next.empty() && text.empty() && snapshots.empty()) return "已连接，暂无学习词。";
    require(saved && !text.empty() && next == hash(text), L"服务器未确认保存最新快照。");
    put(state, L"base", next);
    put(state, L"native_peers", revision);
    return "已同步，有效词条 " + std::to_string(validate(text, id)) + " 条。";
  }
  throw L"两端词库仍在变化，请稍后重试。";
}

string protect(string data, bool encrypt) {
  DATA_BLOB in{DWORD(data.size()), reinterpret_cast<BYTE*>(data.data())}, out{};
  DWORD flags = CRYPTPROTECT_UI_FORBIDDEN;
  require(encrypt ? CryptProtectData(&in, nullptr, nullptr, nullptr, nullptr, flags, &out)
                  : CryptUnprotectData(&in, nullptr, nullptr, nullptr, nullptr, flags, &out),
          L"当前 Windows 用户无法访问设备凭据。");
  string result(reinterpret_cast<char*>(out.pbData), out.cbData);
  SecureZeroMemory(out.pbData, out.cbData);
  LocalFree(out.pbData);
  return result;
}

struct Lock {
  HANDLE file;
  explicit Lock(const fs::path& folder) {
    fs::create_directories(folder);
    file = CreateFileW((folder / "sync.lock").c_str(), GENERIC_READ | GENERIC_WRITE,
                       FILE_SHARE_READ | FILE_SHARE_WRITE, nullptr, OPEN_ALWAYS, 0, nullptr);
    OVERLAPPED region{};
    if (file == INVALID_HANDLE_VALUE ||
        !LockFileEx(file, LOCKFILE_EXCLUSIVE_LOCK | LOCKFILE_FAIL_IMMEDIATELY, 0, 1, 0, &region)) {
      if (file != INVALID_HANDLE_VALUE) CloseHandle(file);
      throw L"另一个同步任务正在执行。";
    }
  }
  ~Lock() { CloseHandle(file); }
};

string timestamp() {
  SYSTEMTIME t;
  GetLocalTime(&t);
  char date[32];
  sprintf_s(date, "%04d-%02d-%02d %02d:%02d", t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute);
  return date;
}

wstring describe(const JsonObject& state) {
  if (!state.Size()) return L"尚未配置。导入手机使用的服务器配置，核对指纹后允许这台电脑。";
  string s = get(state.GetNamedObject(L"profile"), L"url") + "\r\n设备指纹    " +
             get(state, L"fingerprint") + "\r\n自动同步    ";
  if (state.GetNamedBoolean(L"automatic", false)) s += "请先在独立版关闭自动同步";
  else s += state.GetNamedBoolean(L"weasel_auto", false) ? "开启，空闲时每 30 分钟检查" : "关闭";
  string last = get(state, L"last"), status = get(state, L"status");
  if (!last.empty()) s += "\r\n上次回执    " + last;
  if (!status.empty()) s += "\r\n" + status;
  return to_hstring(s).c_str();
}

Result run(Action action, const fs::path& user, const fs::path& exe, const string& input) {
  WCHAR path[32768];
  DWORD n = GetEnvironmentVariableW(L"LOCALAPPDATA", path, ARRAYSIZE(path));
  require(n && n < ARRAYSIZE(path) && fs::path(path).is_absolute(), L"无法访问本地用户目录。");
  auto folder = fs::path(path) / "RimeCloudIME", file = folder / "state.json";
  bool automatic = action == Action::Tick;
  if (automatic && (!fs::exists(file) || !idle())) return {true, {}};
  Lock lock(folder);
  auto state = fs::exists(file) ? parse(read(file, 65536)) : JsonObject();
  auto save = [&] { write(file, to_string(state.Stringify())); };
  if (action == Action::Status) return {true, describe(state)};
  if (automatic && !state.GetNamedBoolean(L"weasel_auto", false)) return {true, {}};
  if (action == Action::Disable) {
    if (state.Size()) {
      flag(state, L"weasel_auto", false);
      save();
    }
    return {true, describe(state)};
  }
  require(!state.GetNamedBoolean(L"automatic", false), L"请先在原独立版关闭自动同步，避免两个任务写入词库。");
  if (action == Action::Disconnect) {
    if (state.Size()) {
      auto account = get(state, L"account");
      fs::remove(folder / (hash(account) + ".dpapi"));
      fs::remove(file);
    }
    return {true, L"已关闭本机云同步并移除凭据。请在服务器撤销旧授权。已合并的词会保留。"};
  }
  if (action == Action::Enable) {
    require(!get(state, L"last").empty(), L"请先完成一次手动同步。");
    flag(state, L"weasel_auto", true);
    save();
    return {true, describe(state)};
  }
  require(action == Action::Configure || state.Size(), L"请从小狼毫菜单打开「云词库设置」导入配置。");
  require(fs::is_regular_file(user / "installation.yaml"), L"请先部署输入方案并输入一次中文。");
  Installation install(user);
  Profile profile(action == Action::Configure ? parse(input) : state.GetNamedObject(L"profile"));
  string secret;
  if (!state.Size()) {
    secret = random_id();
    auto account = profile.account(install.id, secret);
    JsonObject server;
    put(server, L"url", profile.url);
    put(server, L"certificate", profile.pem);
    state.SetNamedValue(L"profile", server);
    put(state, L"device", install.id);
    put(state, L"account", account);
    put(state, L"fingerprint", fingerprint(secret));
    flag(state, L"automatic", false);
    flag(state, L"weasel_auto", false);
    auto blob = folder / (hash(account) + ".dpapi");
    write(blob, protect(secret, true));
    try { save(); } catch (...) { fs::remove(blob); throw; }
  } else {
    auto account = get(state, L"account");
    require(get(state, L"device") == install.id, L"安装 ID 已变更，请核对后重新配对。");
    secret = protect(read(folder / (hash(account) + ".dpapi"), 8192, true), false);
    require(std::regex_match(secret, std::regex("[a-f0-9]{64}")) &&
            fingerprint(secret) == get(state, L"fingerprint") &&
            account == profile.account(install.id, secret),
            L"服务器、证书或设备与旧配置不符。切换服务器前请断开原连接。");
  }
  auto failed = [&](const wchar_t* reason) {
    put(state, L"status", timestamp() + "  " + to_string(reason));
    save();
    return Result{false, describe(state)};
  };
  try {
    Hub hub{profile, secret};
    JsonObject request;
    put(request, L"id", install.id);
    if (!hub.post(L"/v1/pair", request).GetNamedBoolean(L"approved")) {
      put(state, L"status", "等待授权。请在管理页核对指纹并允许，30 分钟内有效。");
      save();
      return {action == Action::Configure || action == Action::Pair, describe(state)};
    }
    if (action == Action::Configure || action == Action::Pair) {
      put(state, L"status", "已获授权，可以立即同步。");
    } else {
      auto message = exchange(hub, Dictionary{user, exe, install, automatic}, state);
      put(state, L"last", timestamp() + "  " + message);
      put(state, L"status", "");
    }
    save();
    return {true, describe(state)};
  } catch (const wchar_t* reason) {
    return failed(reason);
  } catch (const hresult_error&) {
    return failed(L"连接或回执无效，请检查网络、服务器地址和证书。");
  }
}
}  // namespace

std::string ReadProfile(const std::filesystem::path& path) { return read(path, 65536); }

std::wstring Preview(const std::string& input) {
  Profile profile(parse(input));
  return wstring(to_hstring(profile.url)) + (profile.pin.empty() ? L"\n使用系统信任的证书" :
      L"\n核对配置中的服务器证书") + L"\n\n配对后服务器能读取同步的学习词。确认申请配对？";
}

Result Run(Action action, const std::filesystem::path& user,
           const std::filesystem::path& deployer, const std::string& input) {
  try {
    return run(action, user, deployer, input);
  } catch (const wchar_t* reason) {
    return {false, reason};
  } catch (...) {
    return {false, L"无法完成操作。请检查服务器配置、设备凭据、输入法及本机文件。"};
  }
}
}  // namespace weasel_cloud
