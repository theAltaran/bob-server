// The 2.8" board's screen: an ILI9341 on one data line, with a separate wire telling commands from data. Part of board.cpp.
#pragma once

static const uint32_t PIXELS = 0;

// The panel's start-up settings: command, how many values, values. From the driver Freenove uses (TFT_eSPI's ILI9341_2).
static const uint8_t START[] = {
  0xCF, 3, 0x00, 0xC1, 0x30, 0xED, 4, 0x64, 0x03, 0x12, 0x81, 0xE8, 3, 0x85, 0x00, 0x78, 0xCB, 5, 0x39, 0x2C, 0x00, 0x34, 0x02,
  0xF7, 1, 0x20, 0xEA, 2, 0x00, 0x00, 0xC0, 1, 0x10, 0xC1, 1, 0x00, 0xC5, 2, 0x30, 0x30, 0xC7, 1, 0xB7,
  0x3A, 1, 0x55,  // 16 bits a pixel
  0x36, 1, 0x48,  // upright, blue first
  0xB1, 2, 0x00, 0x1A, 0xB6, 3, 0x08, 0x82, 0x27, 0xF2, 1, 0x00, 0x26, 1, 0x01,
  0xE0, 15, 0x0F, 0x2A, 0x28, 0x08, 0x0E, 0x08, 0x54, 0xA9, 0x43, 0x0A, 0x0F, 0x00, 0x00, 0x00, 0x00,
  0xE1, 15, 0x00, 0x15, 0x17, 0x07, 0x11, 0x06, 0x2B, 0x56, 0x3C, 0x05, 0x10, 0x0F, 0x3F, 0x3F, 0x0F,
  0x11, 0,
};
static const uint8_t THEN[] = { 0x21, 0, 0x29, 0 };  // once it's awake: this panel's colours are inverted; on

static void bytes(const uint8_t* data, int size, bool command) {
  uint8_t values[16];
  memcpy(values, data, size);
  spi_transaction_t t = {};
  t.length = size * 8;
  t.tx_buffer = values;
  digitalWrite(DC, command ? LOW : HIGH);
  ESP_ERROR_CHECK_WITHOUT_ABORT(spi_device_polling_transmit(spi, &t));
}

static void command(uint8_t what, const uint8_t* data, int size) {
  digitalWrite(CS, LOW);
  bytes(&what, 1, true);
  if (size) bytes(data, size, false);
  digitalWrite(CS, HIGH);
}

static void settings(const uint8_t* s, size_t size) {
  for (size_t i = 0; i < size; i += 2 + s[i + 1]) command(s[i], s + i + 2, s[i + 1]);
}

static void screen_begin() {
  pinMode(CS, OUTPUT); digitalWrite(CS, HIGH);
  pinMode(DC, OUTPUT); digitalWrite(DC, HIGH);
  pinMode(LIGHT, OUTPUT); digitalWrite(LIGHT, LOW);
  spi_bus_config_t bus = {};
  bus.mosi_io_num = MOSI_PIN; bus.miso_io_num = -1; bus.sclk_io_num = SCLK;  // nothing is read back
  bus.quadwp_io_num = bus.quadhd_io_num = -1;
  bus.data4_io_num = bus.data5_io_num = bus.data6_io_num = bus.data7_io_num = -1;
  bus.max_transfer_sz = STRIP * HEIGHT * 2;
  ESP_ERROR_CHECK(spi_bus_initialize(SPI2_HOST, &bus, SPI_DMA_CH_AUTO));
  spi_device_interface_config_t dev = {};
  dev.clock_speed_hz = 40000000;
  dev.spics_io_num = -1;  // one picture is many transfers, so chip select is held by hand
  dev.queue_size = 2;
  ESP_ERROR_CHECK(spi_bus_add_device(SPI2_HOST, &dev, &spi));
  for (auto& s : strips) s = (uint16_t*)heap_caps_malloc(STRIP * HEIGHT * 2, MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL);
  command(0x01, nullptr, 0);  // reset: its reset wire is the board's own, so a restart alone doesn't
  delay(150);
  settings(START, sizeof START);
  delay(120);
  settings(THEN, sizeof THEN);
  delay(20);
}

static void picture_start() {
  const uint8_t across[] = { 0, 0, (HEIGHT - 1) >> 8, (HEIGHT - 1) & 255 }, down[] = { 0, 0, (WIDTH - 1) >> 8, (WIDTH - 1) & 255 }, pixels = 0x2C;
  command(0x2A, across, 4);
  command(0x2B, down, 4);
  digitalWrite(CS, LOW);
  bytes(&pixels, 1, true);
  digitalWrite(DC, HIGH);  // what follows is pixels
}
