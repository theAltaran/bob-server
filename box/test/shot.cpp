// Draws the box's screen on an ordinary computer. Usage: shot OUT.ppm FACE STATE CAPTION [SCENE.bin SECONDS, or a timer's SECONDS]
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <string>
#include <vector>

#include "../src/picture.h"

int main(int argc, char** argv) {
  std::vector<uint8_t> rings(WIDTH * HEIGHT), scene;
  std::vector<uint16_t> all(WIDTH * HEIGHT);
  make_rings(rings.data());
  Picture p;
  std::string state = argv[3];
  p.online(state != "offline");
  p.step(1);
  p.face(face_named(argv[2])); p.caption(argv[4]);
  p.state(state == "listening" ? LISTENING : state == "talking" ? TALKING : IDLE);
  if (state == "setup") p.message("Let's get connected", argv[4]);
  if (state == "muted") { p.muted(true); }
  if (state == "ask") p.offer("0.8", true);
  if (state == "later") p.offer("0.8", false);
  if (state == "update") { p.offer("0.8", false); p.updating(atoi(argv[4])); }
  if (argc == 6) p.timer(atof(argv[5]) * 1000);
  if (state == "moon" || state == "bed") p.moon(true);
  if (state == "bed") p.bedtime(true);
  if (state == "battery") p.battery(atoi(argv[4]));
  if (argc > 6) {
    std::ifstream f(argv[5], std::ios::binary);
    scene.assign(std::istreambuf_iterator<char>(f), {});
    if (!p.scene(scene.data(), scene.size())) { puts("bad scene"); return 1; }
  }
  int until = argc > 6 ? (int)(atof(argv[6]) * 1000) : 1500;
  for (int t = 33; t < until; t += 33) { if (state == "talking") p.loud(.6f); if (state == "muted") p.volume(60); p.step(t); }
  auto from = std::chrono::steady_clock::now();
  for (int x = 0; x < WIDTH; x += 32) { Canvas c{ &all[x * HEIGHT], x, x + 32 }; p.draw(c, rings.data()); }
  printf("%lld us\n", (long long)std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now() - from).count());
  FILE* out = fopen(argv[1], "wb");
  fprintf(out, "P6 %d %d 255\n", WIDTH, HEIGHT);
  for (int y = 0; y < HEIGHT; y++) for (int x = 0; x < WIDTH; x++) {
    uint16_t v = all[x * HEIGHT + HEIGHT - 1 - y];
    fputc((v >> 11) * 255 / 31, out); fputc(((v >> 5) & 63) * 255 / 63, out); fputc((v & 31) * 255 / 31, out);
  }
  fclose(out);
}
