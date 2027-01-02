// First-time setup: the box makes its own Wi-Fi network with one page for your Wi-Fi, boB's address and the device key.
#pragma once
#include <Preferences.h>

struct Settings {
  String wifi, password, server, key;
  int volume = 100;
  bool upside_down = false;
  void load();
  void save() const;
};

String setup_begin(const Settings& now);  // returns the words to show on the screen
bool setup_loop();  // true once new settings are saved
