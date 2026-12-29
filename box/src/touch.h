// Reading the touch chips. Nothing here depends on the hardware. read(register, to, size) returns whether it worked.
#pragma once
#include <stdint.h>

// The 3.5" board: the ST77922's touch half.
class Touch {
 public:
  int points = 0;  // how many fingers the chip follows. 0: it hasn't answered yet

  // Whether a finger is down, and where on the panel, which is built upright.
  template <class Read> bool poll(Read read, int& across, int& along) {
    uint8_t news = 0, all[7 * 10];
    if (!points) {
      uint8_t status = 0xFF, most = 0;
      if (!read(0x0001, &status, 1) || (status & 0x0F) == 1 || !read(0x0009, &most, 1) || !most || most > 10) return false;
      points = most;
    }
    if (!read(0x0010, &news, 1) || !(news & 8)) return false;
    // Every finger must be read, even to follow one: until the last one is, the chip reports nothing new.
    if (!read(0x0014, all, 7 * points)) return false;
    for (int i = 0; i < points; i++) {
      const uint8_t* p = all + 7 * i;
      if (!(p[0] & 0x80)) continue;
      across = (p[0] & 0x3F) << 8 | p[1];
      along = (p[2] & 0x3F) << 8 | p[3];
      return true;
    }
    return false;
  }
};

// The 2.8" board: an FT6336, or nothing on the model without touch.
class TouchFT6336 {
 public:
  int points = 0;

  template <class Read> bool poll(Read read, int& across, int& along) {
    uint8_t p[5];
    if (!points) {
      uint8_t maker = 0;
      if (tries_ > 150) return false;  // about 5 seconds: there isn't one
      tries_++;
      if (!read(0xA8, &maker, 1) || !maker || maker == 0xFF) return false;
      points = 2;
    }
    if (!read(0x02, p, 5)) return false;
    int fingers = p[0] & 15;
    if (fingers < 1 || fingers > 2) return false;
    across = (p[1] & 15) << 8 | p[2];
    along = (p[3] & 15) << 8 | p[4];
    return true;
  }

 private:
  int tries_ = 0;
};
