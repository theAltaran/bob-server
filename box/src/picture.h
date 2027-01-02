// What boB looks like at one moment. Same shapes as buddy/page.html. Nothing here depends on the hardware.
#pragma once
#include <stddef.h>
#include <string.h>

#include "draw.h"

enum Face { CONTENT, HAPPY, EXCITED, CURIOUS, THINKING, SLEEPY, GRUMPY, CONFUSED };
enum State { IDLE, LISTENING, WORKING, TALKING };
Face face_named(const char* name);

class Picture {
 public:
  // Set these any time, from the drawing thread.
  void face(Face f);
  void caption(const char* words);
  void note(const char* words);  // shown for a few seconds in place of the caption
  void state(State s) { state_ = s; }
  void online(bool on) { online_ = on; if (on) offline_[0] = 0; }
  void offline_note(const char* why);  // what to say while not connected; "" for the usual
  void muted(bool on) { muted_ = on; }
  void loud(float level) { mouth_ += (level - mouth_) * .5f; }  // how loud boB is right now, 0 to 1
  void volume(int percent) { volume_ = percent; volume_until_ = now_ + 1500; }
  void timer(uint32_t left);  // milliseconds until it rings, counted down from here on. 0 for none
  bool timer_alone() const { return online_ && !data_ && state_ == IDLE && !(now_ < note_until_ && note_[0]) && (!caption_[0] || !strncmp(caption_, "timer ", 6)); }
  bool counting() const { return timer_ && (int32_t)(timer_ + 8000 - now_) > 0; }  // a little longer, until boB rings
  void battery(int percent) { battery_ = percent; battery_until_ = now_ + 10000; }  // a gauge, for a few seconds
  // Asking to update. `version` "" for nothing to ask; while not `asking` it's only an arrow in the corner.
  void offer(const char* version, bool asking);
  void updating(int percent) { updating_ = percent; }  // the whole screen, while a new program loads. -1 to stop
  void moon(bool shown) { moon_ = shown; }  // the sleep button, in the corner
  void bedtime(bool asking) { bedtime_ = asking; }  // asking whether to sleep
  enum Button { NONE, LATER, UPDATE, ARROW, MOON, STAY, SLEEP };
  Button button(float x, float y) const;  // what's under a finger
  void message(const char* title, const char* words);  // the whole screen as text, e.g. for setup. Lines split by \n, big after a \1; "" to stop
  bool scene(const uint8_t* data, size_t size);  // must stay valid until scene_over()
  void end_scene() { data_ = nullptr; }
  bool scene_over() const { return !data_; }

  void step(uint32_t now);  // milliseconds. Call once per frame, then draw every strip
  void draw(Canvas& c, const uint8_t* rings) const;  // rings: see make_rings

 private:
  struct Antic { const char* paths[4]; bool eyes, right_eye_only; float x, y; uint16_t ms; };
  void expression(Canvas& c, const Place& at) const;
  void stage(Canvas& c, const Place& at) const;
  void countdown(Canvas& c) const;
  void choices(Canvas& c, const char* no, const char* yes) const;
  float moon_y() const { return offered_[0] && online_ ? 84 : 30; }  // below the arrow
  void words(Canvas& c, const char* s, float bottom, float size, uint32_t colour, int most) const;
  static const Antic ANTICS[];

  uint32_t now_ = 0, face_at_ = 0, scene_at_ = 0, note_until_ = 0, volume_until_ = 0, battery_until_ = 0, timer_ = 0, blink_at_ = 3000, antic_at_ = 4000, antic_until_ = 0, seed_ = 1;
  Face face_ = CONTENT;
  State state_ = IDLE;
  bool asking_ = false, moon_ = false, bedtime_ = false, online_ = false, muted_ = false, loops_ = false, lowers_ = false;
  int volume_ = 0, battery_ = 0, updating_ = -1, antic_ = -1, fps_ = 20;
  float mouth_ = 0, show_ = 0, gaze_x_ = 0, gaze_y_ = 0, blink_ = 1, drop_ = 0;
  uint32_t mood_ = 0x58c98b;
  char caption_[160] = "", note_[160] = "", offline_[160] = "", title_[48] = "", message_[400] = "", offered_[24] = "";
  const uint8_t *data_ = nullptr, *end_ = nullptr, *frame_ = nullptr;
  size_t size_ = 0;
  uint32_t at_frame_ = 0;
  uint32_t shaded_ = 0;
  uint16_t shades_[16][256];  // 16 slightly different roundings, or the few colours the screen has show as bands
};

// The background glow: for each pixel, how far it is from the middle, 0 to 255. WIDTH * HEIGHT bytes, in panel order.
void make_rings(uint8_t* rings);
