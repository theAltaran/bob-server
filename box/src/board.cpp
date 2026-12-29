#include "board.h"

#include <Arduino.h>
#include <ESP_I2S.h>
#include <Wire.h>
#include <driver/spi_master.h>
#include <esp_heap_caps.h>

#include "draw.h"

namespace board {

// --- screen: an ST77922 on four data lines ---

static const int CS = 10, SCLK = 12, D0 = 11, D1 = 13, D2 = 14, D3 = 9, LIGHT = 41;
static const int TOUCH = 0x55, TOUCH_RESET = 48, TOUCH_INT = 47, SDA_PIN = 38, SCL_PIN = 39;
static const int MCLK = 17, BCLK = 18, WS = 21, DOUT = 15, DIN = 16, AMP = 1, CODEC = 0x18;
static const int BATTERY = 8;  // through two equal resistors, so it reads half. Freenove's other boards use 9

static spi_device_handle_t spi;
static uint16_t* strips[2];
static bool sending = false, flipped = false;
static spi_transaction_t pixels_out;

// The panel's start-up settings: command, how many values, values. From the maker.
static const uint8_t START[] = {
  0xF1, 1, 0x00, 0x60, 3, 0x00, 0x00, 0x00, 0x65, 1, 0x80, 0x79, 1, 0x06, 0x7B, 3, 0x00, 0x08, 0x08,
  0x80, 11, 0x55, 0x62, 0x2F, 0x17, 0xF0, 0x52, 0x70, 0xD2, 0x52, 0x62, 0xEA, 0x81, 4, 0x26, 0x52, 0x72, 0x27, 0x84, 2, 0x92, 0x25,
  0x87, 6, 0x10, 0x10, 0x58, 0x00, 0x02, 0x3A,
  0x88, 15, 0x00, 0x00, 0x2C, 0x10, 0x04, 0x00, 0x00, 0x00, 0x01, 0x01, 0x01, 0x01, 0x01, 0x00, 0x06, 0x89, 3, 0x00, 0x00, 0x00,
  0x8A, 11, 0x13, 0x00, 0x2C, 0x00, 0x00, 0x2C, 0x10, 0x10, 0x00, 0x3E, 0x19, 0x8B, 9, 0x15, 0xB1, 0xB1, 0x44, 0x96, 0x2C, 0x10, 0x97, 0x8E,
  0x8C, 13, 0x1D, 0xB1, 0xB1, 0x44, 0x96, 0x2C, 0x10, 0x50, 0x0F, 0x01, 0xC5, 0x12, 0x09, 0x8D, 1, 0x0C, 0x8E, 6, 0x33, 0x01, 0x0C, 0x13, 0x01, 0x01,
  0xB3, 2, 0x00, 0x30, 0xF1, 1, 0x00, 0x71, 1, 0xD0, 0x66, 2, 0x02, 0x3F, 0xBE, 3, 0x26, 0x00, 0x9D,
  0x70, 12, 0x01, 0xA0, 0x11, 0x40, 0xE0, 0x00, 0x11, 0x69, 0x11, 0x00, 0x00, 0x1A,
  0x90, 9, 0x04, 0x04, 0x55, 0x74, 0x00, 0x40, 0x43, 0x27, 0x27, 0x91, 9, 0x04, 0x04, 0x55, 0x75, 0x00, 0x40, 0x42, 0x27, 0x27,
  0x92, 10, 0x04, 0x44, 0x55, 0xC0, 0x06, 0x00, 0x07, 0x05, 0x90, 0x27, 0x93, 10, 0x04, 0x43, 0x11, 0x00, 0x00, 0x00, 0x00, 0x05, 0x90, 0x27,
  0x94, 6, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x95, 5, 0x96, 0x16, 0x00, 0x00, 0xFF,
  0x96, 12, 0x44, 0x53, 0x03, 0x12, 0x23, 0x24, 0x06, 0x05, 0x94, 0x27, 0x00, 0x44, 0x97, 12, 0x44, 0x53, 0x47, 0x56, 0x20, 0x20, 0x02, 0x01, 0x94, 0x27, 0x00, 0x44,
  0xBA, 5, 0x55, 0x94, 0x2D, 0x94, 0x27, 0x9A, 7, 0x40, 0x00, 0x06, 0x00, 0x00, 0x00, 0x00, 0x9B, 7, 0x00, 0x00, 0x06, 0x00, 0x00, 0x00, 0x00,
  0x9C, 13, 0x5C, 0x12, 0x00, 0x00, 0x10, 0x12, 0x00, 0x00, 0x10, 0x02, 0x00, 0x00, 0x00, 0x9D, 8, 0x8A, 0x51, 0x00, 0x00, 0x00, 0x80, 0x1E, 0x01,
  0x9E, 7, 0x51, 0x00, 0x00, 0x00, 0x80, 0x1E, 0x01, 0xB4, 12, 0x1D, 0x1C, 0x1E, 0x0B, 0x14, 0x02, 0x13, 0x09, 0x1E, 0x00, 0x1E, 0x10,
  0xB5, 12, 0x1D, 0x1C, 0x1E, 0x0A, 0x15, 0x03, 0x11, 0x08, 0x1E, 0x01, 0x1E, 0x12, 0xB6, 7, 0x77, 0x77, 0x00, 0x0A, 0xFF, 0x0A, 0xFF,
  0x86, 14, 0xCD, 0x04, 0xB1, 0x02, 0x58, 0x12, 0x58, 0x0C, 0x13, 0x01, 0xA5, 0x00, 0xA5, 0xA5,
  0xB7, 16, 0x07, 0x0A, 0x0E, 0x06, 0x05, 0x03, 0x2B, 0x03, 0x03, 0x42, 0x07, 0x10, 0x10, 0x2E, 0x3F, 0x0D,
  0xB8, 16, 0x07, 0x0A, 0x0D, 0x05, 0x05, 0x02, 0x2B, 0x02, 0x03, 0x42, 0x06, 0x10, 0x0F, 0x2E, 0x3F, 0x0D,
  0xB9, 2, 0x23, 0x23, 0xBF, 6, 0x10, 0x14, 0x14, 0x0B, 0x0B, 0x0B, 0xF2, 1, 0x00, 0x73, 5, 0x04, 0xDA, 0x12, 0x54, 0x47,
  0x77, 5, 0x6B, 0x5B, 0xFD, 0xC3, 0xC5, 0x7A, 2, 0x15, 0x27, 0x7B, 2, 0x04, 0x57, 0x7E, 2, 0x01, 0x0E, 0xBF, 1, 0x36, 0xE3, 2, 0x40, 0x40,
  0xF0, 1, 0x00, 0xD0, 1, 0x00, 0x2A, 4, 0x00, 0x00, 0x01, 0x3F, 0x2B, 4, 0x00, 0x00, 0x01, 0xDF, 0x21, 0, 0x11, 0,
};
static const uint8_t THEN[] = { 0x29, 0, 0x2C, 0, 0x3A, 1, 0x01, 0x36, 1, 0x00, 0x35, 1, 0x01 };  // once it's awake

static void command(uint8_t what, const uint8_t* data, int size) {
  uint8_t values[16];
  if (size) memcpy(values, data, size);
  spi_transaction_ext_t t = {};
  t.base.flags = SPI_TRANS_VARIABLE_CMD | SPI_TRANS_VARIABLE_ADDR;
  t.base.cmd = 0x02; t.base.addr = what << 8;
  t.command_bits = 8; t.address_bits = 24;
  t.base.length = size * 8;
  t.base.tx_buffer = size ? values : nullptr;
  digitalWrite(CS, LOW);
  ESP_ERROR_CHECK_WITHOUT_ABORT(spi_device_polling_transmit(spi, (spi_transaction_t*)&t));
  digitalWrite(CS, HIGH);
}

static void settings(const uint8_t* s, size_t size) {
  for (size_t i = 0; i < size; i += 2 + s[i + 1]) command(s[i], s + i + 2, s[i + 1]);
}

static void screen_begin() {
  pinMode(CS, OUTPUT); digitalWrite(CS, HIGH);
  pinMode(LIGHT, OUTPUT); digitalWrite(LIGHT, LOW);
  spi_bus_config_t bus = {};
  bus.data0_io_num = D0; bus.data1_io_num = D1; bus.data2_io_num = D2; bus.data3_io_num = D3; bus.sclk_io_num = SCLK;
  bus.data4_io_num = bus.data5_io_num = bus.data6_io_num = bus.data7_io_num = -1;
  bus.max_transfer_sz = STRIP * HEIGHT * 2;
  bus.flags = SPICOMMON_BUSFLAG_MASTER | SPICOMMON_BUSFLAG_QUAD;
  ESP_ERROR_CHECK(spi_bus_initialize(SPI2_HOST, &bus, SPI_DMA_CH_AUTO));
  spi_device_interface_config_t dev = {};
  dev.clock_speed_hz = 80000000;
  dev.spics_io_num = -1;  // one picture is many transfers, so chip select is held by hand
  dev.flags = SPI_DEVICE_HALFDUPLEX;
  dev.queue_size = 2;
  ESP_ERROR_CHECK(spi_bus_add_device(SPI2_HOST, &dev, &spi));
  for (auto& s : strips) s = (uint16_t*)heap_caps_malloc(STRIP * HEIGHT * 2, MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL);
  settings(START, sizeof START);
  delay(120);
  settings(THEN, sizeof THEN);
  delay(20);
}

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
  digitalWrite(LIGHT, HIGH);  // off until there was a first picture to show
  const uint8_t across[] = { 0, 0, (HEIGHT - 1) >> 8, (HEIGHT - 1) & 255 }, down[] = { 0, 0, (WIDTH - 1) >> 8, (WIDTH - 1) & 255 };
  command(0x2A, across, 4);
  command(0x2B, down, 4);
  command(0x2C, nullptr, 0);
  spi_transaction_ext_t t = {};
  t.base.flags = SPI_TRANS_VARIABLE_CMD | SPI_TRANS_VARIABLE_ADDR;
  t.base.cmd = 0x32; t.base.addr = 0x3C << 8;  // what follows is pixels, on four lines
  t.command_bits = 8; t.address_bits = 24;
  digitalWrite(CS, LOW);
  ESP_ERROR_CHECK_WITHOUT_ABORT(spi_device_polling_transmit(spi, (spi_transaction_t*)&t));
}

void frame_send(uint16_t* p, int columns) {
  int n = columns * HEIGHT;
  if (flipped) for (int i = 0; i < n / 2; i++) { uint16_t a = p[i]; p[i] = __builtin_bswap16(p[n - 1 - i]); p[n - 1 - i] = __builtin_bswap16(a); }
  else for (int i = 0; i < n; i++) p[i] = __builtin_bswap16(p[i]);
  wait_sent();
  pixels_out = {};
  pixels_out.flags = SPI_TRANS_MODE_QIO;
  pixels_out.length = n * 16;
  pixels_out.tx_buffer = p;
  sending = spi_device_queue_trans(spi, &pixels_out, portMAX_DELAY) == ESP_OK;
}

void turned(bool upside_down) { flipped = upside_down; }
bool turned() { return flipped; }

// --- touch ---

static bool read_touch(uint16_t at, uint8_t* to, int size) {
  Wire.beginTransmission(TOUCH);
  Wire.write(at >> 8); Wire.write(at & 255);
  if (Wire.endTransmission(false) || Wire.requestFrom(TOUCH, size) != size) return false;
  for (int i = 0; i < size; i++) to[i] = Wire.read();
  return true;
}

bool touch(int& x, int& y) {
  static bool down = false;
  static int lx, ly;
  uint8_t news = 0, p[7];
  if (!read_touch(0x0010, &news, 1)) return down = false;
  if (news & 8) {
    down = read_touch(0x0014, p, 7) && p[0] & 0x80;
    if (down) {
      int across = (p[0] & 0x3F) << 8 | p[1], along = (p[2] & 0x3F) << 8 | p[3];
      lx = along; ly = HEIGHT - 1 - across;
      if (flipped) { lx = WIDTH - 1 - lx; ly = HEIGHT - 1 - ly; }
    }
  } else down = false;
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

void volume(int percent) { codec(0x32, percent <= 0 ? 0 : min(percent, 100) * 256 / 100 - 1); }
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
  pinMode(TOUCH_RESET, OUTPUT); pinMode(TOUCH_INT, INPUT);
  digitalWrite(TOUCH_RESET, LOW); delay(100); digitalWrite(TOUCH_RESET, HIGH); delay(100);
  Wire.begin(SDA_PIN, SCL_PIN, 100000);
  Wire.setTimeOut(20);
  return sound_begin();
}

}
