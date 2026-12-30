// How bright the screen is: less when nobody needs boB for a while, and off after longer. Nothing here depends on the hardware.
#pragma once
#include <stdint.h>
#include <string.h>

class Light {
 public:
  enum Idle : uint8_t { DIM_OFF, DIM, OFF, ON };  // what to do when idle: dim, then off; only dim; off right away; stay on
  static const uint32_t MINUTE = 60000, FIRST = 10 * MINUTE, SECOND = 60 * MINUTE;

  static Idle named(const char* name) { return !strcmp(name, "dim") ? DIM : !strcmp(name, "off") ? OFF : !strcmp(name, "on") ? ON : DIM_OFF; }

  void set(Idle idle, int bright) { idle_ = idle; bright_ = bright < 1 ? 1 : bright > 100 ? 100 : bright; }
  Idle idle() const { return idle_; }
  int bright() const { return bright_; }

  void used(uint32_t now) { used_ = now; dark_ = false; }  // someone needs boB, or he has something to say

  // Once per picture. Milliseconds in, and percent of full power out.
  float step(uint32_t now) {
    uint32_t quiet = now - used_, passed = now - at_;
    at_ = now;
    // It stays like this until it's used, also when the clock starts again at 0 after 49 days.
    bool dim = !dark_ && quiet >= FIRST && idle_ != ON;
    dark_ = dark_ ? idle_ == OFF || idle_ == DIM_OFF : (idle_ == OFF && quiet >= FIRST) || (idle_ == DIM_OFF && quiet >= SECOND);
    if (idle_ != DIM_OFF && idle_ != OFF && quiet >= SECOND) used_ = now - SECOND;  // for the same reason
    float want = dark_ ? 0 : dim ? bright_ * .2f : bright_;
    float most = 100.f * passed / (want > level_ ? 250 : 2500);  // on at once, off slowly
    level_ = level_ < want - most ? level_ + most : level_ > want + most ? level_ - most : want;
    return level_;
  }

  bool dark() const { return dark_; }  // so the first tap only wakes it
  bool out() const { return dark_ && level_ <= 0; }  // nothing to see, so nothing to draw

 private:
  uint32_t used_ = 0, at_ = 0;
  float level_ = 100;
  bool dark_ = false;
  Idle idle_ = DIM_OFF;
  int bright_ = 100;
};
