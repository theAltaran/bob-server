// boB on your desk. This only shows, listens and speaks: what boB does is decided by the server (buddy/box.py).
//
// Each kind of box is a section in platformio.ini. On one without a touch screen, a short press of BOOT is the tap.
// Tap: talk to boB, or stop him talking. Hold for a second: microphone off or on. Slide up or down: volume.
// When boB's server has another version, the screen asks whether to update, unless an admin sent it to be loaded right away.
// A short press of BOOT does the same, in case the touch screen doesn't work.
// The moon in the corner, if boB's settings show it, puts the box to sleep until it's touched or BOOT is pressed.
// BOOT button for three seconds: Wi-Fi setup. So does holding the screen for six, but only while there's no connection.
#include <Arduino.h>
#include <ArduinoJson.h>
#include <NetworkClientSecure.h>
#include <Update.h>
#include <WiFi.h>
#include <atomic>
#include <esp_ota_ops.h>
#include <freertos/idf_additions.h>
#include <freertos/stream_buffer.h>

#include "board.h"
#include "light.h"
#include "picture.h"
#include "setup_page.h"
#include "version.h"
#include "websocket.h"

SET_LOOP_TASK_STACK_SIZE(16 * 1024);

static const size_t PIECE = 2560;  // bytes of sound per message: 80 ms
static const int BOOT_BUTTON = 0;

static Settings settings;
static Picture picture;
static uint8_t* rings;
static StreamBufferHandle_t heard, speech;
static std::atomic<bool> muted{ false }, connected{ false }, hush{ false };
static std::atomic<bool> agreed{ false }, leaving{ false }, updating{ false };  // Update was tapped; going to sleep; a new program is being loaded
static std::atomic<bool> unproven{ false };  // a new program that hasn't reached boB yet
static std::atomic<float> level{ 0 };
static bool sound = false, talking = false;
static Light light;
static String why;  // the reason for the last start, for the server's log

// From the network to the screen, and taps the other way.
enum What { BED, VOLUME, LIGHT, TIMER, ONLINE, FACE, STATE, SCENE, END, NOTE, BATTERY, OFFER, PROGRESS };
struct News { What what; int n; uint8_t* data; char text[160]; };
static QueueHandle_t news, taps;

static void tell(What what, int n = 0, const char* text = "", uint8_t* data = nullptr) {
  News e = { what, n, data, "" };
  strlcpy(e.text, text, sizeof e.text);
  if (xQueueSend(news, &e, pdMS_TO_TICKS(500)) != pdTRUE) free(data);
}

// --- sound ---

static void microphone_task(void*) {
  static uint8_t piece[PIECE];
  while (true) {
    size_t n = 0;
    while (n < PIECE) { size_t got = board::hear(piece + n, PIECE - n); if (!got) delay(5); n += got; }
    if (connected && !muted && !updating && xStreamBufferSpacesAvailable(heard) >= PIECE) xStreamBufferSend(heard, piece, PIECE, 0);
  }
}

static void speaker_task(void*) {
  static uint8_t piece[1280];
  bool playing = false;
  uint32_t last = 0;
  while (true) {
    if (hush) { while (xStreamBufferReceive(speech, piece, sizeof piece, 0)) {} level = 0; hush = false; }
    if (!playing) {
      if (!xStreamBufferBytesAvailable(speech)) { delay(10); continue; }
      board::amplifier(true);
      delay(120);  // let the amplifier settle, and a little sound collect in case Wi-Fi is slow
      playing = true;
    }
    size_t n = xStreamBufferReceive(speech, piece, sizeof piece, pdMS_TO_TICKS(20)) & ~1;
    if (n) {
      int16_t* s = (int16_t*)piece;
      int most = 0;
      for (size_t i = 0; i < n / 2; i++) most = max(most, abs((int)s[i]));
      level = min(1.f, most / 14000.f);
      board::say(piece, n);
      last = millis();
    } else {
      level = 0;
      if (millis() - last > 400) { board::amplifier(false); playing = false; }
    }
  }
}

// --- the connection ---

static NetworkClient plain;
static NetworkClientSecure secure;
static WsReader reader;
static uint8_t outgoing[PIECE + 8];
static uint8_t* scene = nullptr;
static size_t scene_size = 0, scene_have = 0;

static bool send(Client& c, uint8_t kind, size_t size) {  // from outgoing + 8
  size_t total;
  uint8_t* start = ws_wrap(outgoing, size, kind, esp_random(), total);
  return c.write(start, total) == total;
}

// A new program goes in the box's other slot, so this one stays whole until the new one has been checked.
static size_t update_size = 0, update_have = 0;

static void update_stop() {
  if (!updating) return;
  Update.abort();
  updating = false;
  tell(PROGRESS, -1);
}

static void update_failed(Client& c) {
  int n = snprintf((char*)outgoing + 8, 200, "{\"t\":\"failed\",\"why\":\"%s\"}", Update.errorString());
  Serial.printf("update failed: %s\n", Update.errorString());
  send(c, 1, min(n, 199));
  update_stop();
}

static void update_start(Client& c, size_t size) {
  if (!agreed.exchange(false) || updating) return;  // never without a tap, or an admin having said "now"
  updating = true;
  update_size = size; update_have = 0;
  if (!Update.begin(size)) return update_failed(c);
  tell(PROGRESS, 0);
}

static void update_piece(Client& c, uint8_t* data, size_t size) {
  if (!updating) return;
  if (update_have + size > update_size || Update.write(data, size) != size) return update_failed(c);
  int before = update_have * 100ull / update_size;
  update_have += size;
  int now = update_have * 100ull / update_size;
  if (now != before) tell(PROGRESS, now);
  if (update_have < update_size) return;
  if (!Update.end()) return update_failed(c);  // checks all of it
  Preferences p;
  p.begin("bob", false); p.putString("why", "updated from " VERSION); p.end();
  delay(700);  // to show 100%
  ESP.restart();
}

static void received(Client& c, uint8_t kind, uint8_t* data, size_t size) {
  if (kind == 8) return c.stop();
  if (kind == 9 && size <= 125) { memcpy(outgoing + 8, data, size); send(c, 10, size); return; }
  if (kind == 2 && size > 1 && data[0] == 'A') { xStreamBufferSend(speech, data + 1, size - 1, 0); return; }
  if (kind == 2 && size > 1 && data[0] == 'F') return update_piece(c, data + 1, size - 1);
  if (kind == 2 && size > 1 && data[0] == 'S') {
    if (!scene || scene_have + size - 1 > scene_size) return;
    memcpy(scene + scene_have, data + 1, size - 1);
    scene_have += size - 1;
    if (scene_have == scene_size) { tell(SCENE, scene_size, "", scene); scene = nullptr; }
    return;
  }
  if (kind != 1) return;
  JsonDocument d;
  if (deserializeJson(d, (const char*)data, size)) return;
  String t = d["t"] | "";
  if (t == "hello") {
    board::gain(d["gain"] | 4);
    if (unproven.exchange(false)) esp_ota_mark_app_valid_cancel_rollback();  // it works: keep this program
  }
  else if (t == "offer") tell(OFFER, d["now"] | false, d["version"] | "");
  else if (t == "update") {
    if (strcmp(d["model"] | MODEL, MODEL)) return;  // another kind of box's program would leave this one dark
    update_start(c, d["size"] | 0);
  }
  else if (t == "face") tell(FACE, face_named(d["face"] | "content"), d["caption"] | "");
  else if (t == "state") {
    String s = d["state"] | "idle";
    tell(STATE, s == "listening" ? LISTENING : s == "working" ? WORKING : s == "talking" ? TALKING : IDLE, d["note"] | "");
  }
  else if (t == "timer") tell(TIMER, constrain(d["left"] | 0, 0, 90000000));
  else if (t == "light") tell(LIGHT, constrain(d["bright"] | 100, 1, 100) | (d["show"] | false) << 8 | (d["moon"] | false) << 9, d["idle"] | "");
  else if (t == "sleep") tell(BED);
  else if (t == "volume") tell(VOLUME, constrain(d["percent"] | 0, 0, 100));
  else if (t == "battery") tell(BATTERY, constrain(d["percent"] | 0, 0, 100));
  else if (t == "end") tell(END, strcmp(d["scene"] | "", "wheel") == 0);
  else if (t == "hush") { hush = sound; while (hush) delay(2); }
  else if (t == "scene") {
    free(scene);
    scene_size = d["size"] | 0; scene_have = 0;
    scene = scene_size > 0 && scene_size < 500000 ? (uint8_t*)ps_malloc(scene_size) : nullptr;
    // The running wheel is the one scene that ends when boB is done, so remember which this is.
    tell(NOTE, 1, d["scene"] | "");
  }
}

static const char* dial(Client*& client) {  // null if it worked, or what's wrong
  bool tls = settings.server.startsWith("https://");
  String host = settings.server.substring(tls ? 8 : 7);
  int colon = host.lastIndexOf(':'), port = tls ? 443 : 80;
  String name = host;
  if (colon > 0) { port = host.substring(colon + 1).toInt(); name = host.substring(0, colon); }
  if (tls) { secure.useBuiltinCACertBundle(); secure.setHandshakeTimeout(10); client = &secure; }
  else client = &plain;
  client->stop();
  client->setTimeout(8000);
  if (!client->connect(name.c_str(), port)) return tls ? "can't reach boB, or his https isn't right" : "can't reach boB's address";
  uint8_t raw[16];
  char key[25];
  esp_fill_random(raw, sizeof raw);
  for (int i = 0, bits = 0, have = 0, at = 0; i < 24; i++) {  // base64
    if (i >= 22) { key[i] = '='; continue; }
    while (have < 6) { bits = bits << 8 | (at < 16 ? raw[at] : 0); at++; have += 8; }
    have -= 6;
    key[i] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"[(bits >> have) & 63];
  }
  key[24] = 0;
  client->print("GET /api/v1/box HTTP/1.1\r\nHost: " + host + "\r\nAuthorization: Bearer " + settings.key +
                "\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: " + key + "\r\n\r\n");
  String head;
  for (uint32_t from = millis(); !head.endsWith("\r\n\r\n");) {
    if (client->available()) head += (char)client->read();
    else if (millis() - from > 8000 || !client->connected()) break;
    else delay(5);
    if (head.length() > 4000) break;
  }
  int code = head.startsWith("HTTP/1.") ? head.substring(9, 12).toInt() : 0;
  if (code == 101) { ((NetworkClient*)client)->setNoDelay(true); return nullptr; }
  client->stop();
  Serial.printf("boB answered %d\n", code);
  return code == 401 ? "my key doesn't work. Make a new one in boB's Settings" : code == 403 ? "boB doesn't answer to that address" :
         code == 404 ? "boB needs updating on the server" : "boB gave a strange answer";
}

static const char* const TAPS[] = { "tap", "muted", "update", "sleep", "volume" };
static int VOLUME_CHANGED = 4;

static void network_task(void*) {
  static uint8_t incoming[2048];
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.setAutoReconnect(true);
  WiFi.begin(settings.wifi.c_str(), settings.password.c_str());
  for (uint32_t since = millis(), wait = 2000;; delay(wait)) {
    if (leaving) continue;
    if (WiFi.status() != WL_CONNECTED) {
      wait = 500;
      if (millis() - since > 25000) tell(ONLINE, 0, "can't join your Wi-Fi. Hold BOOT for 3 seconds to change it");
      continue;
    }
    Client* client;
    const char* problem = dial(client);
    if (problem) {
      Serial.println(problem);
      tell(ONLINE, 0, problem);
      wait = min<uint32_t>(max<uint32_t>(wait, 1000) * 2, 30000);
      continue;
    }
    wait = 2000;
    Serial.println("connected to boB");
    reader.reset();
    xStreamBufferReset(heard);
    int old;
    while (xQueueReceive(taps, &old, 0)) {}
    connected = true;
    tell(ONLINE, 1);
    send(*client, 1, snprintf((char*)outgoing + 8, 250, "{\"t\":\"hello\",\"model\":\"" MODEL "\",\"version\":\"%s\",\"updates\":true,\"sleeps\":true,\"volume\":%d,\"touch\":%d,\"why\":\"%s\"}", VERSION, settings.volume, board::touch_points(), why.c_str()));
    uint32_t last_in = millis(), last_ping = millis(), measured = 0;
    bool ok = true;
    while (ok && client->connected()) {
      int tap;
      while (ok && xQueueReceive(taps, &tap, 0)) {
        size_t n = sprintf((char*)outgoing + 8, "{\"t\":\"%s\",\"percent\":%d}", TAPS[tap], settings.volume);  // the percent is for "volume"
        ok = send(*client, 1, n);
      }
      while (ok && xStreamBufferBytesAvailable(heard) >= PIECE) {
        xStreamBufferReceive(heard, outgoing + 8, PIECE, 0);
        ok = send(*client, 2, PIECE);
      }
      for (int n; ok && (n = client->available()) > 0;) {
        n = client->read(incoming, min<int>(n, sizeof incoming));
        if (n <= 0) break;
        last_in = millis();
        ok = reader.feed(incoming, n, [&](uint8_t kind, uint8_t* data, size_t size) { received(*client, kind, data, size); });
        if (xStreamBufferBytesAvailable(heard) >= PIECE || millis() - last_ping > 8000) break;  // don't let the microphone wait on a long scene
      }
      if (ok && (!measured || millis() - measured > 30000)) {
        measured = millis();
        ok = send(*client, 1, sprintf((char*)outgoing + 8, "{\"t\":\"battery\",\"mv\":%d}", board::battery()));
      }
      if (ok && millis() - last_ping > 8000) { last_ping = millis(); ok = send(*client, 9, 0); }
      if (millis() - last_in > 25000) ok = false;
      delay(4);
    }
    client->stop();
    connected = false;
    agreed = false;
    update_stop();
    hush = sound;
    free(scene); scene = nullptr;
    Serial.println("lost boB");
    tell(ONLINE, 0, "");
    since = millis();
  }
}

// --- the screen ---

static uint8_t* showing = nullptr;
static bool wheel = false, coming_wheel = false;
static char offered[24] = "";  // the version boB has for us, if it isn't this one
static bool asking = false, unattended = false;  // unattended: load it without asking, once nobody needs boB
static uint32_t asked_at = 0;
static bool moon = false, bedtime = false;  // the sleep button is shown; it was tapped, and the question is on the screen
static uint32_t bedtime_at = 0, left_at = 0;
static State doing = IDLE;

static void draw() {
  picture.step(millis());
  if (picture.scene_over() && showing) { free(showing); showing = nullptr; }
  float shine = light.step(millis());
  if (light.out()) return board::light(0);
  board::frame_start();
  for (int x = 0, i = 0; x < WIDTH; x += board::STRIP, i++) {
    Canvas c{ board::strip(i), x, x + board::STRIP };
    picture.draw(c, rings);
    board::frame_send(c.pixels, board::STRIP);
  }
  board::light(shine);  // after the picture, or it would first show an old one
}

static void good_night() {
  static int sleeping = 3;
  if (leaving || updating || unproven) return;  // a new program has to reach boB before any restart
  leaving = true; left_at = millis(); bedtime = false;
  light.used(left_at);
  picture.message("Good night", board::touch_points() ? "Tap the screen to wake me" : "Press BOOT to wake me");
  xQueueSend(taps, &sleeping, 0);
}

static void hear_news() {
  News e;
  while (xQueueReceive(news, &e, 0)) switch (e.what) {
    case BED: good_night(); break;
    case VOLUME:
      light.used(millis());  // someone is choosing it now
      settings.volume = e.n; settings.save();
      board::volume(e.n); picture.volume(e.n);
      xQueueSend(taps, &VOLUME_CHANGED, 0);
      break;
    case LIGHT: {
      Light::Idle idle = Light::named(e.text);
      int bright = e.n & 255;
      bool button = e.n >> 9 & 1;
      if (e.n >> 8 & 1) light.used(millis());  // someone is choosing it now, so show it
      if (idle == light.idle() && bright == light.bright() && button == moon) break;
      light.set(idle, bright); moon = button;
      Preferences p;  // kept, so a restart at night isn't bright
      p.begin("bob", false); p.putUChar("idle", idle); p.putUChar("bright", bright); p.putBool("moon", moon); p.end();
      break;
    }
    case ONLINE:
      picture.online(e.n);
      if (static bool said = false; e.n && !said) { said = true; picture.note(why.indexOf("updated from") >= 0 ? "All updated! I'm boB " VERSION " now" : "boB " VERSION); }
      if (!e.n) { offered[0] = 0; asking = unattended = false; doing = IDLE; talking = false; picture.state(IDLE); picture.end_scene(); picture.offline_note(e.text); }
      break;
    case FACE: picture.caption(e.text); picture.face((Face)e.n); break;
    case STATE: doing = (State)e.n; talking = e.n == TALKING; picture.state((State)e.n); if (e.text[0]) picture.note(e.text); break;
    case NOTE: coming_wheel = !strcmp(e.text, "wheel"); break;
    case OFFER: strlcpy(offered, e.text, sizeof offered); 
      unattended = e.n;
      if (unattended) { asking = false; break; }
      light.used(millis()); asking = true; asked_at = millis();
      break;
    case PROGRESS:
      picture.updating(e.n);
      if (e.n < 0) picture.note("The update didn't work, so I'm still on " VERSION);
      break;
    case TIMER: picture.timer(e.n); break;
    case BATTERY: picture.battery(e.n); break;
    case END: if (!e.n || wheel) picture.end_scene(); break;
    case SCENE:
      picture.end_scene();
      free(showing);
      showing = e.data;
      wheel = coming_wheel;
      if (!picture.scene(showing, e.n)) { free(showing); showing = nullptr; }
      break;
  }
}

static void set_up() {
  picture.message("Just a moment", "Looking for Wi-Fi networks");
  draw();
  picture.message("Let's get connected (" VERSION ")", setup_begin(settings).c_str());
  uint32_t last = 0, used = millis();
  for (; !setup_loop(); delay(2)) {
    if (millis() - last > 100) { last = millis(); draw(); }
    if (WiFi.softAPgetStationNum()) used = millis();
    if (settings.wifi.length() && settings.key.length() && millis() - used > 180000) ESP.restart();  // here by accident: carry on as before
  }
  picture.message("Saved!", "Waking up");
  draw();
  for (uint32_t from = millis(); millis() - from < 1500; delay(2)) setup_loop();
  ESP.restart();
}

static void ask_for_setup(const char* reason) {  // restart into it, so it has the Wi-Fi to itself
  Preferences p;
  p.begin("bob", false); p.putBool("setup", true); p.putString("why", reason); p.end();
  ESP.restart();
}

static void ask() {  // for a minute, unless there's something else going on. After that it's an arrow in the corner
  if (millis() - asked_at > 60000) asking = false;
  picture.offer(offered, asking && doing == IDLE);
  if (millis() - bedtime_at > 20000 || doing != IDLE) bedtime = false;
  picture.bedtime(bedtime);
  picture.moon(moon && board::touch_points());
}

static void update_now() {
  static int yes = 2;
  asking = false; agreed = true;
  picture.note("Getting the update");
  xQueueSend(taps, &yes, 0);
}

static bool pressed_button(int x, int y) {
  switch (picture.button(x, y)) {
    case Picture::LATER: asking = false; return true;
    case Picture::ARROW:
      if (doing != IDLE) return false;  // stopping an alarm comes first
      asking = true; asked_at = millis(); return true;
    case Picture::UPDATE: update_now(); return true;
    case Picture::MOON: bedtime = true; bedtime_at = millis(); return true;
    case Picture::STAY: bedtime = false; return true;
    case Picture::SLEEP: good_night(); return true;
    default: return bedtime || (asking && doing == IDLE);  // a miss does nothing
  }
}

static void fingers() {
  static bool down = false, slid = false, waking = false;
  static uint32_t from, seen;
  static int start, across, volume;
  int x, y;
  if (updating || leaving) { down = false; return; }
  bool now = board::touch(x, y);
  if (now) seen = millis();
  if (now && !down) waking = light.dark();
  if (now) light.used(millis());
  if (now && !down) { down = true; slid = false; from = millis(); start = y; across = x; volume = settings.volume; return; }
  if (!down) return;
  if (now) {
    if (abs(y - start) > HEIGHT * 3 / 40) slid = true;
    if (slid) {
      int v = constrain(volume + (start - y) * 100 / (HEIGHT * 11 / 16), 0, 100);
      if (v != settings.volume) { settings.volume = v; board::volume(v); }
      picture.volume(v);
    } else if (!connected && millis() - from > 6000) ask_for_setup("screen held for setup");
    return;
  }
  if (millis() - seen < 90) return;  // the screen skips a beat now and then
  down = false;
  int tap = 0, long_press = 1;
  if (slid) { settings.save(); xQueueSend(taps, &VOLUME_CHANGED, 0); }
  else if (waking) {}  // that tap was only to see him
  else if (pressed_button(across, start)) {}
  else if (seen - from > 900) {
    muted = !muted;
    picture.muted(muted);
    if (muted) xQueueSend(taps, &long_press, 0);
  } else if (muted && !talking) picture.note("My microphone is off. Hold me for a second to turn it on");
  else xQueueSend(taps, &tap, 0);
}

extern "C" bool verifyRollbackLater() { return true; }  // Arduino would call a new program good before it has done anything

void setup() {
  Serial.begin(115200);
  pinMode(BOOT_BUTTON, INPUT_PULLUP);
  settings.load();
  news = xQueueCreate(24, sizeof(News));
  taps = xQueueCreate(4, sizeof(int));
  heard = xStreamBufferCreateWithCaps(PIECE * 12, 1, MALLOC_CAP_SPIRAM);
  speech = xStreamBufferCreateWithCaps(256 * 1024, 1, MALLOC_CAP_SPIRAM);
  rings = (uint8_t*)ps_malloc(WIDTH * HEIGHT);
  sound = board::begin();
  board::turned(settings.upside_down);
  Serial.printf("boB's box, " MODEL ", version " VERSION ". PSRAM %u, sound %s\n", (unsigned)ESP.getPsramSize(), sound ? "ok" : "NOT FOUND");
  if (!rings || !heard || !speech) { Serial.println("not enough memory: is PSRAM on?"); while (true) delay(1000); }
  make_rings(rings);
  esp_ota_img_states_t slot;
  unproven = esp_ota_get_state_partition(esp_ota_get_running_partition(), &slot) == ESP_OK && slot == ESP_OTA_IMG_PENDING_VERIFY;
  Preferences p;
  p.begin("bob", false);
  bool asked = p.getBool("setup", false);
  if (asked) p.remove("setup");
  if (p.getBool("sleep", false)) {  // it restarted to go to sleep, as nothing else is running yet
    p.remove("sleep");  // so without power for a moment, it wakes up too
    p.putString("why", board::sleep()); p.end();
    ESP.restart();
  }
  moon = p.getBool("moon", false);
  static const char* const REASONS[] = { "unknown", "power on", "reset pin", "restart", "crash", "interrupt watchdog", "task watchdog", "other watchdog", "deep sleep", "power dip", "sdio" };
  int reason = esp_reset_reason();
  why = reason < 11 ? REASONS[reason] : String(reason);
  light.set((Light::Idle)min<int>(p.getUChar("idle", 0), Light::ON), p.getUChar("bright", 100));
  if (p.isKey("why")) { why += ", " + p.getString("why"); if (!asked) p.remove("why"); }
  p.end();
  if (asked || !settings.wifi.length() || !settings.key.length()) set_up();
  board::volume(settings.volume);
  if (sound) {
    xTaskCreatePinnedToCore(microphone_task, "microphone", 4096, nullptr, 6, nullptr, 0);
    xTaskCreatePinnedToCore(speaker_task, "speaker", 4096, nullptr, 7, nullptr, 1);
  } else picture.note("I can't find my sound chip");
  xTaskCreatePinnedToCore(network_task, "network", 16 * 1024, nullptr, 4, nullptr, 0);
}

void loop() {
  static uint32_t pressed = 0, frames = 0, counted = 0, alone = 0;
  static bool woke = false;  // this press of BOOT did
  uint32_t start = millis();
  hear_news();
  if (leaving && start - left_at > 2500) {
    Preferences p;
    p.begin("bob", false); p.putBool("sleep", true); p.end();
    ESP.restart();
  }
  if (doing != IDLE || updating || picture.counting()) light.used(start);
  if (connected) alone = start;
  else if (start - alone > 60000 && start - alone < 61000) light.used(start);  // to show what's wrong, unless boB is only restarting
  ask();
  if (unattended && offered[0] && connected && doing == IDLE && !picture.counting() && !leaving && !bedtime) { unattended = false; update_now(); }
  fingers();
  if (unproven && start > 300000) esp_ota_mark_app_invalid_rollback_and_reboot();  // back to the program that worked
  picture.loud(level);
  draw();
  if (digitalRead(BOOT_BUTTON) || updating || leaving) {
    static int tap = 0;
    if (pressed && start - pressed > 60 && !updating && !leaving) {
      if (woke) {}
      else if (offered[0] && asking) update_now();
      else if (offered[0] && doing == IDLE) { asking = true; asked_at = start; }
      else if (!board::touch_points()) xQueueSend(taps, &tap, 0);  // no touch screen: this button is the tap
    }
    pressed = 0;
  }
  else if (!pressed) { pressed = start; woke = light.dark(); light.used(start); }
  else if (start - pressed > 3000) ask_for_setup("BOOT held for setup");
  frames++;
  if (start - counted > 30000) {
    Serial.printf("%u pictures a second, %u bytes free\n", (unsigned)(frames * 1000 / (start - counted)), (unsigned)ESP.getFreeHeap());
    counted = start; frames = 0;
  }
  uint32_t took = millis() - start;
  delay(took < 33 ? 33 - took : 1);
}
