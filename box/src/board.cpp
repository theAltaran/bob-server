#include "board.h"

#include <Arduino.h>
#include <ESP_I2S.h>
#include <Wire.h>
#include <driver/gpio.h>
#include <driver/spi_master.h>
#include <esp_heap_caps.h>
#include <esp_sleep.h>
#include <soc/usb_serial_jtag_struct.h>

#include "draw.h"
#include "touch.h"

namespace board {

// --- pins, from Freenove's samples ---

#if defined(BOARD_FREENOVE_3_5)
static const int CS = 10, SCLK = 12, D0 = 11, D1 = 13, D2 = 14, D3 = 9, LIGHT = 41;
static const int TOUCH = 0x55, TOUCH_RESET = 48, TOUCH_INT = 47, SDA_PIN = 38, SCL_PIN = 39;
static const int MCLK = 17, BCLK = 18, WS = 21, DOUT = 15, DIN = 16, AMP = 1, CODEC = 0x18;
static const int BATTERY = 8;  // through two equal resistors, so it reads half
#elif defined(BOARD_FREENOVE_2_8)
static const int CS = 10, SCLK = 12, MOSI_PIN = 11, DC = 46, LIGHT = 45;
static const int TOUCH = 0x38, TOUCH_RESET = 18, TOUCH_INT = 17, SDA_PIN = 16, SCL_PIN = 15;
static const int MCLK = 4, BCLK = 5, WS = 7, DOUT = 8, DIN = 6, AMP = 1, CODEC = 0x18;
static const int BATTERY = 9;  // the same
#else
#error "Which board? Set it in platformio.ini"
#endif

// --- screen ---

static spi_device_handle_t spi;
static uint16_t* strips[2];
static bool sending = false, flipped = false;
static spi_transaction_t pixels_out;

#ifdef BOARD_FREENOVE_3_5
#include "screen_st77922.h"
#else
#include "screen_ili9341.h"
#endif

uint16_t* strip(int which) { return strips[which & 1]; }

static void wait_sent() {
  if (!sending) return;
  spi_transaction_t* done;
  spi_device_get_trans_result(spi, &done, portMAX_DELAY);
  sending = false;
}

void frame_start() {
  wait_sent();
  digitalWrite(CS, HIGH);
  picture_start();
}

void frame_send(uint16_t* p, int columns) {
  int n = columns * HEIGHT;
  if (flipped) for (int i = 0; i < n / 2; i++) { uint16_t a = p[i]; p[i] = __builtin_bswap16(p[n - 1 - i]); p[n - 1 - i] = __builtin_bswap16(a); }
  else for (int i = 0; i < n; i++) p[i] = __builtin_bswap16(p[i]);
  wait_sent();
  pixels_out = {};
  pixels_out.flags = PIXELS;
  pixels_out.length = n * 16;
  pixels_out.tx_buffer = p;
  sending = spi_device_queue_trans(spi, &pixels_out, portMAX_DELAY) == ESP_OK;
}

void light(float percent) {
  static int last = -1;
  int on = percent <= 0 ? 0 : constrain((int)(percent * 10.24f + .5f), 4, 1024);  // the least it shows anything at
  if (on != last) ledcWrite(LIGHT, last = on);
}

void turned(bool upside_down) { flipped = upside_down; }
bool turned() { return flipped; }

// --- touch ---

static uint32_t asked = 0, answered = 0;  // for the log, when it's woken up

static bool read_touch(uint16_t at, uint8_t* to, int size) {
  asked++;
  Wire.beginTransmission(TOUCH);
#ifdef BOARD_FREENOVE_3_5
  Wire.write(at >> 8);
#endif
  Wire.write(at & 255);
  if (Wire.endTransmission(false) || Wire.requestFrom(TOUCH, size) != size) return false;
  for (int i = 0; i < size; i++) to[i] = Wire.read();
  answered++;
  return true;
}

#ifdef BOARD_FREENOVE_3_5
static Touch chip;
#else
static TouchFT6336 chip;
#endif
int touch_points() { return chip.points; }

bool touch(int& x, int& y) {
  static int lx, ly;
  int across, along;
  bool down = chip.poll(read_touch, across, along);
  if (down) {
    lx = along; ly = HEIGHT - 1 - across;
    if (flipped) { lx = WIDTH - 1 - lx; ly = HEIGHT - 1 - ly; }
  }
  x = lx; y = ly;
  return down;
}

int battery() {
  int sum = 0;
  analogReadMilliVolts(BATTERY);  // the first one can be off
  for (int i = 0; i < 32; i++) sum += analogReadMilliVolts(BATTERY);
  return sum * 2 / 32;
}

// --- sound: an ES8311 ---

static I2SClass i2s;

static bool codec(uint8_t reg, uint8_t value) {
  Wire.beginTransmission(CODEC);
  Wire.write(reg); Wire.write(value);
  return Wire.endTransmission() == 0;
}

static const int LOUDEST = 70;  // percent of what the chip can do, at full volume. More is too much for these speakers
void volume(int percent) { codec(0x32, percent <= 0 ? 0 : max(1, min(percent, 100) * LOUDEST * 256 / 10000 - 1)); }
void gain(int steps) { codec(0x16, constrain(steps, 0, 7)); }
void amplifier(bool on) { digitalWrite(AMP, on ? LOW : HIGH); }

static bool sound_begin() {
  pinMode(AMP, OUTPUT); amplifier(false);
  i2s.setPins(BCLK, WS, DOUT, DIN, MCLK);
  if (!i2s.begin(I2S_MODE_STD, 16000, I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_MONO, I2S_STD_SLOT_LEFT)) return false;
  if (!codec(0x00, 0x1F)) return false;  // reset
  delay(20);
  static const uint8_t SETTINGS[][2] = {
    { 0x00, 0x00 }, { 0x00, 0x80 }, { 0x01, 0x3F },  // on, with every clock
    { 0x06, 0x03 }, { 0x02, 0x00 }, { 0x03, 0x10 }, { 0x04, 0x10 }, { 0x05, 0x00 }, { 0x07, 0x00 }, { 0x08, 0xFF },  // 16 kHz from a 4.096 MHz clock
    { 0x09, 0x0C }, { 0x0A, 0x0C },  // 16-bit I2S, both ways
    { 0x0D, 0x01 }, { 0x0E, 0x02 }, { 0x12, 0x00 }, { 0x13, 0x10 }, { 0x1C, 0x6A }, { 0x37, 0x08 },  // power up
    { 0x17, 0xC8 }, { 0x14, 0x1A },  // analogue microphone
  };
  for (auto& s : SETTINGS) if (!codec(s[0], s[1])) return false;
  gain(4);
  return true;
}

size_t hear(uint8_t* data, size_t size) { return i2s.readBytes((char*)data, size); }
void say(const uint8_t* data, size_t size) { i2s.write(data, size); }

bool begin() {
  screen_begin();
  ledcAttach(LIGHT, 25000, 10);  // too fast to see or hear
  ledcWrite(LIGHT, 0);
  pinMode(TOUCH_RESET, OUTPUT); pinMode(TOUCH_INT, INPUT);
  digitalWrite(TOUCH_RESET, LOW); delay(100); digitalWrite(TOUCH_RESET, HIGH); delay(100);
  Wire.begin(SDA_PIN, SCL_PIN, 100000);
  Wire.setTimeOut(20);
  return sound_begin();
}

const char* sleep() {
  static const int BOOT = 0;
  ledcDetach(LIGHT);
  pinMode(LIGHT, OUTPUT); digitalWrite(LIGHT, LOW);
#ifdef BOARD_FREENOVE_2_8
  command(0x28, nullptr, 0); command(0x10, nullptr, 0);  // the panel too. screen_begin wakes it
#endif  // the 3.5" one's touch is the same chip, and would stop with it
  amplifier(false);
  i2s.end();
  codec(0x0E, 0xFF); codec(0x12, 0x02); codec(0x0D, 0xFA);  // sound_begin resets it
  Serial.end();
  USB_SERIAL_JTAG.conf0.usb_pad_enable = 0;  // or a computer would see it come and go all the time
  // Pins keep doing what they do now, also in between.
  for (int pin : { LIGHT, AMP, CS, TOUCH_RESET, TOUCH_INT, SDA_PIN, SCL_PIN, BOOT }) gpio_sleep_sel_dis((gpio_num_t)pin);
  // The touch chip's own signal can't wake every board (GPIO 47 on the 3.5"), so look.
  esp_sleep_enable_timer_wakeup(100000);
  bool settled = false, tapped;  // settled: the finger that sent it to sleep has gone
  static char why[40];
  const uint32_t began = millis();
  asked = answered = 0;
  for (uint32_t since = millis();;) {
    // Touch that doesn't answer may not get along with sleeping. Then only wait, which takes more power but can be woken.
    if (touch_points() || millis() - began < 3000) { esp_light_sleep_start(); delay(1); } else delay(50);
    int x, y;
    tapped = touch(x, y);
    if (tapped || !digitalRead(BOOT)) { if (settled) break; since = millis(); }
    else if (millis() - since > 1000) settled = true;
  }
  for (uint32_t from = millis(); !digitalRead(BOOT) && millis() - from < 5000;) delay(10);  // or it would count as a press after the restart
  USB_SERIAL_JTAG.conf0.usb_pad_enable = 1;
  snprintf(why, sizeof why, "woken by %s, touch %d %u/%u", tapped ? "a tap" : "BOOT", touch_points(), (unsigned)answered, (unsigned)asked);
  return why;
}

}
