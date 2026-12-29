// Tries touch.h on a pretend chip that follows the maker's rules. g++ -std=c++17 -o touch box/test/touch.cpp && ./touch
#include <cstdio>
#include <cstring>

#include "../src/touch.h"

struct Chip {
  static const int POINTS = 5;
  uint8_t shown[256] = {}, next[7 * POINTS] = {};
  bool waiting = false, broken = false;
  Chip() { shown[9] = POINTS; }
  void finger(int slot, int x, int y) {  // slot -1: nobody
    memset(next, 0, sizeof next);
    if (slot >= 0) { uint8_t* p = next + 7 * slot; p[0] = 0x80 | x >> 8; p[1] = x; p[2] = y >> 8; p[3] = y; }
    waiting = true;
  }
  bool read(int at, uint8_t* to, int size) {
    if (broken) return false;
    if (waiting && !(shown[0x10] & 8)) { memcpy(shown + 0x14, next, sizeof next); shown[0x10] |= 8; waiting = false; }
    memcpy(to, shown + at, size);
    int last = 0x14 + 7 * POINTS - 1;
    if (at <= last && at + size > last) shown[0x10] &= ~8;
    return true;
  }
};

int main() {
  Chip chip;
  Touch touch;
  int x = 0, y = 0, bad = 0;
  auto poll = [&] { return touch.poll([&](int at, uint8_t* to, int size) { return chip.read(at, to, size); }, x, y); };
  auto check = [&](bool ok, const char* what) { printf("%s %s\n", ok ? "ok " : "BAD", what); bad += !ok; };
  chip.shown[1] = 1;
  check(!poll() && !touch.points, "waits while the chip starts");
  chip.shown[1] = 0;
  check(!poll() && touch.points == 5, "nobody touching");
  chip.finger(0, 100, 300); check(poll() && x == 100 && y == 300, "touched");
  chip.finger(0, 120, 310); check(poll() && x == 120 && y == 310, "moved");
  chip.finger(-1, 0, 0); check(!poll(), "let go");
  chip.finger(3, 300, 470); check(poll() && x == 300 && y == 470, "touched again, as another finger");
  chip.broken = true; check(!poll(), "no answer counts as not touched");

  uint8_t regs[256] = {};
  bool there = false;
  TouchFT6336 small, none;
  auto read = [&](int at, uint8_t* to, int size) { if (there) memcpy(to, regs + at, size); return there; };
  auto look = [&] { return small.poll(read, x, y); };
  check(!look() && !small.points, "2.8: waits while the chip starts");
  there = true; regs[0xA8] = 0x11;
  check(!look() && small.points == 2, "2.8: nobody touching");
  regs[2] = 1; regs[3] = 0x80; regs[4] = 200; regs[5] = 1; regs[6] = 44;
  check(look() && x == 200 && y == 300, "2.8: touched");
  regs[2] = 0; check(!look(), "2.8: let go");
  regs[2] = 0xFF; check(!look(), "2.8: nonsense counts as not touched");
  there = false;
  for (int i = 0; i < 200; i++) none.poll(read, x, y);
  there = true; check(!none.poll(read, x, y) && !none.points, "2.8: gives up on a board without touch");
  return bad;
}
