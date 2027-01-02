#include "setup_page.h"
#include "version.h"

#include <DNSServer.h>
#include <WebServer.h>
#include <WiFi.h>

void Settings::load() {
  Preferences p;
  p.begin("bob", false);
  wifi = p.getString("wifi", ""); password = p.getString("password", "");
  server = p.getString("server", ""); key = p.getString("key", "");
  // Until 0.9.2.1, 70 was as loud as 100 is now: keep it sounding the same.
  volume = p.isKey("loudness") ? p.getInt("loudness", 100) : min<int>(100, p.getInt("volume", 70) * 10 / 7); upside_down = p.getBool("turned", false);
  p.end();
}

void Settings::save() const {
  Preferences p;
  p.begin("bob", false);
  p.putString("wifi", wifi); p.putString("password", password); p.putString("server", server); p.putString("key", key);
  p.putInt("loudness", volume); p.putBool("turned", upside_down);
  p.end();
}

static WebServer web(80);
static DNSServer dns;
static Settings settings;
static String networks;
static bool saved = false;

static String safe(const String& s) {
  String out;
  for (char c : s) out += c == '<' ? "&lt;" : c == '&' ? "&amp;" : c == '"' ? "&quot;" : c == '\'' ? "&#39;" : String(c);
  return out;
}

static void page(const String& problem) {
  String h = F("<!DOCTYPE html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width'><title>boB's box</title><style>"
               "body{font:17px/1.5 system-ui;background:#0d1512;color:#e9f2ed;max-width:420px;margin:0 auto;padding:20px}label{display:block;margin:14px 0;color:#93a89f}"
               "input:not([type=checkbox]){width:100%;box-sizing:border-box;font:inherit;padding:10px;border-radius:12px;border:1px solid #2a3a34;background:#0e1714;color:#e9f2ed}"
               "button{font:inherit;font-weight:700;width:100%;padding:12px;border:0;border-radius:14px;background:#58c98b}.bad{color:#ff9d8f}</style><h1>boB's box</h1><p>" MODEL "<br>Version " VERSION "</p>");
  if (problem.length()) h += "<p class=bad>" + safe(problem) + "</p>";
  h += "<form method=post action=/save><label>Your Wi-Fi's name (2.4 GHz)<input name=wifi list=n maxlength=32 required autocapitalize=none value=\"" + safe(settings.wifi) + "\"></label><datalist id=n>" + networks + "</datalist>";
  h += String("<label>Wi-Fi password<input name=password type=password maxlength=63 placeholder='") + (settings.wifi.length() ? "leave empty to keep the old one" : "") + "'></label>";
  h += "<label>boB's address<input name=server required autocapitalize=none placeholder='https://bob.example.org or http://192.168.1.5:8090' value=\"" + safe(settings.server) + "\"></label>";
  h += String("<label>Device key, from boB's Settings &gt; Your devices<input name=key type=password maxlength=80 placeholder='") + (settings.key.length() ? "leave empty to keep the old one" : "bob_...") + "'></label>";
  h += String("<label><input type=checkbox name=turned value=1") + (settings.upside_down ? " checked" : "") + "> Turn the picture upside down</label><button>Save</button></form></html>";
  web.send(problem.length() ? 400 : 200, "text/html; charset=utf-8", h);
}

static void save() {
  Settings s = settings;
  String wifi = web.arg("wifi"), server = web.arg("server"), key = web.arg("key");
  server.trim(); key.trim();
  if (web.arg("password").length() || wifi != s.wifi) s.password = web.arg("password");
  s.wifi = wifi; s.upside_down = web.hasArg("turned");
  if (!server.startsWith("http://") && !server.startsWith("https://")) {
    bool name = false;  // a domain gets https; an IP address, a bare name or a port number means the home network
    for (char c : server) name |= isalpha(c);
    server = (name && server.indexOf('.') > 0 && server.indexOf(':') < 0 && !server.endsWith(".local") ? "https://" : "http://") + server;
  }
  int slash = server.indexOf('/', server.indexOf("//") + 2);
  if (slash > 0) server = server.substring(0, slash);
  if (key.length()) s.key = key;
  settings = s;
  if (!wifi.length()) return page("Which Wi-Fi should I use?");
  if (server.length() < 10 || server.indexOf(' ') >= 0) return page("That address doesn't look right.");
  settings.server = server;
  if (!s.key.startsWith("bob_") || s.key.indexOf(' ') >= 0) { settings.key = ""; return page("The device key starts with bob_. Make one in boB's Settings, under Your devices."); }
  settings.save();
  web.send(200, "text/html; charset=utf-8", F("<!DOCTYPE html><meta name=viewport content='width=device-width'><body style='font:20px system-ui;background:#0d1512;color:#e9f2ed;padding:30px'>Saved! boB is waking up on your desk. You can close this and go back to your normal Wi-Fi."));
  saved = true;
}

String setup_begin(const Settings& now) {
  settings = now;
  WiFi.disconnect(true);
  WiFi.mode(WIFI_AP_STA);
  int found = WiFi.scanNetworks();
  for (int i = 0; i < found && i < 20; i++) if (WiFi.SSID(i).length()) networks += "<option value=\"" + safe(WiFi.SSID(i)) + "\">";
  WiFi.scanDelete();
  WiFi.mode(WIFI_AP);
  char password[9];  // new every time, and only on the screen
  for (int i = 0; i < 8; i++) password[i] = "abcdefghjkmnpqrstuvwxyz23456789"[esp_random() % 31];
  password[8] = 0;
  WiFi.softAP("boB-setup", password);
  dns.start(53, "*", WiFi.softAPIP());  // so phones open the page by themselves
  web.on("/", [] { page(""); });
  web.on("/save", HTTP_POST, save);
  web.onNotFound([] { web.sendHeader("Location", "http://192.168.4.1/"); web.send(302); });
  web.begin();
  return String("On your phone or PC, join the Wi-Fi\nboB-setup  with this password:\n\1") + password + "\nThen open this in a browser:\n\1" "192.168.4.1";
}

bool setup_loop() {
  dns.processNextRequest();
  web.handleClient();
  return saved;
}
