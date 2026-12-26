// SPDX-License-Identifier: GPL-3.0-or-later
// Test-only host, never linked or shipped in WeaselServer.
#include "CloudSync.h"
#include <windows.h>
#include <winrt/base.h>
#include <iostream>
#include <map>
using namespace weasel_cloud;
int wmain(int argc, wchar_t** argv) {
  winrt::init_apartment();
  if (argc < 4) return 2;
  const std::map<std::wstring, Action> actions{
      {L"status", Action::Status}, {L"setup", Action::Configure},
      {L"pair", Action::Pair}, {L"sync", Action::Sync}, {L"on", Action::Enable},
      {L"off", Action::Disable}, {L"disconnect", Action::Disconnect}};
  auto result = Run(actions.at(argv[1]), argv[2], argv[3],
                    argc == 5 ? ReadProfile(argv[4]) : "");
  std::cout << winrt::to_string(result.text) << std::endl;
  return result.ok ? 0 : 1;
}
