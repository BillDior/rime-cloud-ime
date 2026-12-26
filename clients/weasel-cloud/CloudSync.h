// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <filesystem>
#include <string>

namespace weasel_cloud {
enum class Action { Status, Configure, Pair, Sync, Enable, Disable, Disconnect, Tick };
struct Result {
  bool ok;
  std::wstring text;
};

// Run on an MTA worker, never on the IPC/message pump.
Result Run(Action action, const std::filesystem::path& user,
           const std::filesystem::path& deployer, const std::string& profile = {});
std::string ReadProfile(const std::filesystem::path& path);
std::wstring Preview(const std::string& profile);
bool Settings();
bool Sync();
void StartTimer();
void StopTimer();
}  // namespace weasel_cloud
