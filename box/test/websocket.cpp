// Checks websocket.h: every message arrives whole however the network cuts it up, and nonsense is refused.
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>

#include "../src/websocket.h"

int main() {
  static WsReader r;
  std::vector<std::string> sent;
  std::string wire;
  for (size_t n : { 0, 1, 125, 126, 127, 4097, 8192, 5 }) {
    std::string m;
    for (size_t i = 0; i < n; i++) m += (char)(rand() & 255);
    wire += (char)0x82;
    if (n < 126) wire += (char)n; else { wire += (char)126; wire += (char)(n >> 8); wire += (char)(n & 255); }
    wire += m; sent.push_back(m);
  }
  for (int round = 0; round < 3000; round++) {
    std::vector<std::string> got;
    for (size_t at = 0; at < wire.size();) {
      size_t n = std::min<size_t>(1 + rand() % (round % 3 ? 2048 : 9), wire.size() - at);
      assert(r.feed((const uint8_t*)wire.data() + at, n, [&](uint8_t k, uint8_t* d, size_t s) { assert(k == 2 && d[s] == 0); got.emplace_back((char*)d, s); }));
      at += n;
    }
    assert(got == sent);
  }
  auto refused = [](std::vector<uint8_t> b) { static WsReader x; x.reset(); return !x.feed(b.data(), b.size(), [](uint8_t, uint8_t*, size_t) {}); };
  assert(refused({ 0x82, 126, 0x20, 0x01 }) && refused({ 0x82, 127 }) && refused({ 0x82, 0x81 }) && refused({ 0x02, 1, 7 }));
  for (size_t n : { 0, 5, 125, 126, 2560 }) {
    std::vector<uint8_t> out(n + 8);
    for (size_t i = 0; i < n; i++) out[8 + i] = i;
    size_t total;
    uint8_t *p = ws_wrap(out.data(), n, 2, 0x12345678, total), *key = out.data() + 4;
    assert(p[0] == 0x82 && total == n + (n < 126 ? 6 : 8) && p + total == out.data() + out.size());
    assert(n < 126 ? p[1] == (0x80 | n) : p[1] == 0xFE && (p[2] << 8 | p[3]) == (int)n);
    for (size_t i = 0; i < n; i++) assert((uint8_t)(out[8 + i] ^ key[i % 4]) == (uint8_t)i);
  }
  puts("websocket ok");
}
