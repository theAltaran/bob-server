// g++ -std=c++17 -o light box/test/light.cpp && ./light
#include <assert.h>
#include <stdio.h>

#include "../src/light.h"

static const uint32_t MIN = Light::MINUTE;
static float run(Light& l, uint32_t& now, uint32_t ms) { float p = 0; for (uint32_t end = now + ms; now != end;) { now += 50; p = l.step(now); } return p; }

static void whole(uint32_t now) {  // from any moment, also just before the clock starts again
  Light l;
  l.used(now); l.step(now);
  assert(run(l, now, 9 * MIN) == 100);
  assert(run(l, now, 2 * MIN) == 20 && !l.dark());
  assert(run(l, now, 48 * MIN) == 20);
  assert(run(l, now, 2 * MIN) == 0 && l.dark() && l.out());
  assert(run(l, now, 600 * MIN) == 0 && l.dark());
  l.used(now);
  assert(!l.dark() && run(l, now, 300) == 100);

  l.set(Light::DIM, 40);
  assert(run(l, now, 5 * MIN) == 40);
  assert(run(l, now, 600 * MIN) == 8 && !l.dark());
  l.set(Light::OFF, 40);
  assert(run(l, now, MIN) == 0 && l.dark());
  l.used(now);
  assert(run(l, now, 9 * MIN) == 40 && run(l, now, 2 * MIN) == 0 && l.out());
  l.set(Light::ON, 100);  // changed while it was dark
  assert(run(l, now, 600 * MIN) == 100 && !l.dark());
}

int main() {
  whole(0); whole(123456789); whole(0u - 30 * MIN); whole(0u - 5 * MIN);
  Light l; uint32_t now = 0;  // 60 days without anyone
  for (int i = 0; i < 60 * 24 * 60; i++) { now += MIN; float p = l.step(now); if (i > 61) assert(p == 0 && l.dark()); }
  Light d; d.set(Light::DIM, 100); now = 0;
  for (int i = 0; i < 60 * 24 * 60; i++) { now += MIN; float p = d.step(now); if (i > 11) assert(p == 20); }
  assert(Light::named("dim") == Light::DIM && Light::named("dim-off") == Light::DIM_OFF && Light::named("off") == Light::OFF && Light::named("on") == Light::ON && Light::named("?") == Light::DIM_OFF);
  puts("ok");
}
