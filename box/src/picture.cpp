#include "picture.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "version.h"

static const uint32_t DARK = 0x0a110e, INK = 0xe9f2ed, DIM = 0x93a89f, TOY = 0xf2c572, RED = 0xd8483b;
static const bool SMALL = WIDTH < 400;
static constexpr float fit(float big, float small) { return SMALL ? small : big; }  // for a 480 x 320 or a 320 x 240 screen
static const float SIZE = fit(1.92f, 1.28f), TOP = fit(6, 4);  // the page's 250 x 160 picture
static const uint32_t MOODS[] = { 0x58c98b, 0xf5b942, 0xf5b942, 0x4fb8e8, 0xa78bfa, 0x6478c8, 0xef6f5e, 0xef6f5e };
static const char* const NAMES[] = { "content", "happy", "excited", "curious", "thinking", "sleepy", "grumpy", "confused" };

struct Eye { float x, y, rx, ry; };
struct Look { Eye left, right; const char* lines; const char* mouth; bool solid; };  // no eye: rx 0
static const Look LOOKS[] = {
  { { 80, 58, 12, 16 }, { 170, 58, 12, 16 }, "", "M103 92Q125 108 147 92", false },
  { {}, {}, "M64 64Q80 40 96 64M154 64Q170 40 186 64", "M98 84H152Q148 116 125 116T98 84Z", true },
  { { 80, 54, 17, 21 }, { 170, 54, 17, 21 }, "", "M96 86H154Q150 122 125 122T96 86Z", true },
  { { 80, 60, 11, 14 }, { 170, 56, 16, 20 }, "M150 26Q170 14 190 26", "M114 98Q126 90 138 98", false },
  { { 80, 52, 11, 14 }, { 170, 52, 11, 14 }, "M62 30L96 26M154 26L188 30", "M112 98H138", false },
  { {}, {}, "M62 58Q80 72 98 58M152 58Q170 72 188 58", "", false },
  { { 80, 62, 11, 13 }, { 170, 62, 11, 13 }, "M60 34L98 46M190 34L152 46", "M103 104Q125 86 147 104", false },
  { { 80, 58, 17, 19 }, { 170, 60, 9, 11 }, "M154 38L188 32", "M98 98Q107 88 116 98T134 98T152 98", false },
};
// Little expressions when nothing is going on. paths: lines, line mouth, solid mouth, tongue
const Picture::Antic Picture::ANTICS[] = {
  { { "", "M103 92Q125 108 147 92" }, true, false, -14, 0, 1300 },
  { { "", "M103 92Q125 108 147 92" }, true, false, 14, 0, 1300 },
  { { "", "M103 92Q125 108 147 92" }, true, false, 0, -9, 1200 },
  { { "M64 60Q80 70 96 60", "M103 92Q125 112 150 88" }, true, true, 0, 0, 900 },  // wink
  { { "", "M119 97Q119 90 125 90T131 97Q131 104 125 104T119 97" }, true, false, 6, -4, 1700 },  // whistle
  { { "M64 60Q80 50 96 60M154 60Q170 50 186 60", "", "M106 84Q125 78 144 84Q146 116 125 118Q104 116 106 84Z" }, false, false, 0, 0, 1900 },  // yawn
  { { "", "M103 92Q125 106 147 92", "", "M128 100Q127 118 137 117Q145 115 142 97Z" }, true, false, 0, 0, 1200 },  // tongue
  { { "M62 34Q80 24 98 34", "M103 92Q125 108 147 92" }, true, false, 0, -3, 1000 },  // one eyebrow
};

static float ease(float x) { x = x < 0 ? 0 : x > 1 ? 1 : x; return x * x * (3 - 2 * x); }
static int16_t read16(const uint8_t* p) { return (int16_t)(p[0] | p[1] << 8); }
static void copy(char* to, size_t size, const char* from) {
  size_t n = strnlen(from, size - 1);
  while (n && from[n] && (from[n] & 0xC0) == 0x80) n--;  // don't cut a letter in half
  memcpy(to, from, n); to[n] = 0;
}

Face face_named(const char* name) {
  for (int i = 0; i < 8; i++) if (!strcmp(name, NAMES[i])) return (Face)i;
  return CONTENT;
}

void make_rings(uint8_t* rings) {
  for (int x = 0; x < WIDTH; x++) for (int y = 0; y < HEIGHT; y++) {
    float u = (x - WIDTH * .5f) / (WIDTH * .8f), v = (y - HEIGHT * .4f) / (HEIGHT * .8f), r = sqrtf(u * u + v * v);
    rings[x * HEIGHT + HEIGHT - 1 - y] = r >= 1 ? 255 : (uint8_t)(r * 255);
  }
}

void Picture::face(Face f) { if (f != face_) { face_ = f; face_at_ = now_; antic_ = -1; } }
void Picture::caption(const char* w) { copy(caption_, sizeof caption_, w); }
void Picture::note(const char* w) { copy(note_, sizeof note_, w); note_until_ = now_ + 6000; }
void Picture::offline_note(const char* w) { copy(offline_, sizeof offline_, w); }
void Picture::message(const char* t, const char* w) { copy(title_, sizeof title_, t); copy(message_, sizeof message_, w); }

void Picture::offer(const char* v, bool asking) { copy(offered_, sizeof offered_, v); asking_ = asking && offered_[0]; }

static const float BUTTON_Y = fit(226, 168), BUTTON_W = fit(200, 140), BUTTON_H = fit(66, 58), LATER_X = fit(30, 15), UPDATE_X = fit(250, 165);

Picture::Button Picture::button(float x, float y) const {
  if (updating_ >= 0 || message_[0]) return NONE;
  if (!asking_ && !bedtime_) {
    if (x >= 66) return NONE;
    if (offered_[0] && online_ && y < 58) return ARROW;
    return moon_ && state_ == IDLE && fabsf(y - moon_y()) < 36 ? MOON : NONE;
  }
  if (y < BUTTON_Y - 12) return NONE;
  if (asking_) return x < WIDTH / 2.f ? LATER : UPDATE;
  return x < WIDTH / 2.f ? STAY : SLEEP;
}

bool Picture::scene(const uint8_t* data, size_t size) {
  if (size < 7 || data[0] != 1 || !data[1]) return false;
  // Check every frame now, so drawing can trust them.
  for (size_t at = 4; at < size;) {
    if (at + 3 > size) return false;
    size_t next = at + 2 + (uint16_t)read16(data + at);
    if (next > size || next < at + 3) return false;
    for (size_t op = at + 3; op < next;) {
      if (op + 4 > next) return false;
      uint8_t kind = data[op], n = data[op + 3];
      if (kind < 1 || kind > 5 || data[op + 1] > 6) return false;
      op += 4 + (kind == 1 || kind == 4 ? n * 4 : kind == 5 ? 4 + n : 8);
      if (op > next) return false;
    }
    at = next;
  }
  data_ = data; size_ = size; fps_ = data[1]; loops_ = data[2] & 1; lowers_ = data[2] & 2;
  scene_at_ = now_; frame_ = data + 4; at_frame_ = 0;
  drop_ = lowers_ && !caption_[0] ? 27 : 0;
  return true;
}

void Picture::step(uint32_t now) {
  float dt = (now - now_) / 1000.f;
  if (dt > .2f) dt = .2f;
  now_ = now;
  auto random = [this](uint32_t below) { seed_ = seed_ * 1103515245 + 12345 + now_; return (seed_ >> 16) % below; };

  if (data_) {
    uint32_t want = (now - scene_at_) * fps_ / 1000;
    while (data_ && at_frame_ < want) {
      frame_ += 2 + (uint16_t)read16(frame_); at_frame_++;
      if (frame_ < data_ + size_) continue;
      if (loops_) { frame_ = data_ + 4; scene_at_ = now; at_frame_ = 0; break; }
      data_ = nullptr;
    }
  }
  show_ += ((data_ ? 1 : 0) - show_) * (1 - expf(-dt * 5));
  if (!data_ && show_ < .004f) show_ = 0;

  bool calm = !data_ && online_ && state_ == IDLE && face_ == CONTENT && !message_[0];
  if (antic_ >= 0 && (!calm || now > antic_until_)) { antic_ = -1; antic_at_ = now + 1200 + random(5000); }
  if (!calm && now + 1500 > antic_at_) antic_at_ = now + 1500;
  if (calm && antic_ < 0 && now > antic_at_) { antic_ = random(8); antic_until_ = now + ANTICS[antic_].ms; }

  float gx = data_ ? (int8_t)frame_[2] : antic_ >= 0 ? ANTICS[antic_].x : 0, gy = data_ ? 9 : antic_ >= 0 ? ANTICS[antic_].y : 0;
  float k = 1 - expf(-dt * 9);
  gaze_x_ += (gx - gaze_x_) * k; gaze_y_ += (gy - gaze_y_) * k;

  if (now > blink_at_ + 260) blink_at_ = now + 2500 + random(4000);
  int in = (int)(now - blink_at_);
  blink_ = in > 0 && in < 260 ? .08f + .92f * fabsf(in - 130) / 130 : 1;
  if (state_ != TALKING) mouth_ *= 1 - k;

  mood_ = mix(mood_, online_ || message_[0] ? MOODS[face_] : 0x77827d, 1 - expf(-dt * 3.5f));
  if (mood_ != shaded_) {
    static const uint8_t ORDER[] = { 0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5 };
    shaded_ = mood_;
    for (int i = 0; i < 256; i++) {
      float u = .14f * (1 - i / 255.f), rgb[3];
      for (int k = 0; k < 3; k++) { float a = (DARK >> (16 - 8 * k)) & 255, b = (mood_ >> (16 - 8 * k)) & 255; rgb[k] = a + (b - a) * u; }
      for (int j = 0; j < 16; j++) {
        float up = (ORDER[j] + .5f) / 16;
        shades_[j][i] = (int)(rgb[0] / 8 + up) << 11 | (int)(rgb[1] / 4 + up) << 5 | (int)(rgb[2] / 8 + up);
      }
    }
  }
}

void Picture::expression(Canvas& c, const Place& at) const {
  float t = now_ / 1000.f;
  if (face_ == HAPPY || face_ == EXCITED) {
    float s = at.scale();
    c.oval(at.on(50, 86), 13 * s, 7 * s, 0xff8fa3, .55f);
    c.oval(at.on(200, 86), 13 * s, 7 * s, 0xff8fa3, .55f);
  }
  Place p = within(at, place(1, gaze_x_, gaze_y_));
  if (face_ == EXCITED) p = within(p, place(1, 0, -3 + 3 * cosf(t * 9)));
  if (face_ == THINKING) p = within(p, place(1, 9 * sinf(t * 2.1f), 0));
  if (face_ == CONFUSED) p = within(p, place(1, 0, 0, .07f * sinf(t * 2.1f), 125, 70));
  float since = (now_ - face_at_) / 350.f;
  if (since < 1) p = within(p, place(.9f + .1f * ease(since), 125 * .1f * (1 - ease(since)), 70 * .1f * (1 - ease(since))));

  float s = p.scale();
  auto eye = [&](const Eye& e) {
    if (!e.rx) return;
    c.oval(p.on(e.x, e.y), e.rx * s, e.ry * s * blink_, mood_);
    if (blink_ > .5f) c.oval(p.on(e.x + e.rx * .3f, e.y - e.ry * .35f), e.rx * .3f * s, e.rx * .3f * s, DARK);
  };
  bool talking = state_ == TALKING;
  if (antic_ >= 0) {
    const Antic& a = ANTICS[antic_];
    if (a.eyes) { if (!a.right_eye_only) eye(LOOKS[0].left); eye(LOOKS[0].right); }
    if (a.paths[0]) c.path(a.paths[0], p, 6, mood_);
    if (a.paths[1]) c.path(a.paths[1], p, 6, mood_);
    if (a.paths[2]) c.path(a.paths[2], p, 0, mood_);
    if (a.paths[3]) c.path(a.paths[3], p, 0, TOY);
    return;
  }
  const Look& l = LOOKS[face_];
  eye(l.left); eye(l.right);
  c.path(l.lines, p, 6, mood_);
  if (talking) c.oval(at.on(125, 98), 20 * at.scale(), (3 + 15 * fminf(1, mouth_)) * at.scale(), mood_);
  else if (face_ == SLEEPY) c.oval(p.on(125, 98), 8 * s, 6 * s, mood_);
  else c.path(l.mouth, p, l.solid ? 0 : 6, mood_);
}

void Picture::stage(Canvas& c, const Place& at) const {
  static const uint32_t COLOURS[] = { 0, TOY, 0xff6b5e, 0x5ec8ff, 0xffd84d, 0xc58bff, INK };
  float s = at.scale(), alpha = fminf(1, (now_ - scene_at_) / 350.f);
  const uint8_t *op = frame_ + 3, *end = frame_ + 2 + (uint16_t)read16(frame_);
  auto point = [&](const uint8_t* p) { return at.on(read16(p) / 10.f, read16(p + 2) / 10.f + drop_); };
  while (op < end) {
    uint8_t kind = op[0], third = op[2], n = op[3];
    uint32_t colour = op[1] ? COLOURS[op[1]] : mood_;
    op += 4;
    if (kind == 1 || kind == 4) {
      Point pts[64];
      int m = n > 64 ? 64 : n;
      for (int i = 0; i < m; i++) pts[i] = point(op + i * 4);
      if (kind == 1) c.lines(pts, m, third / 10.f * s, colour, alpha);
      else c.fill(pts, m, colour, third / 255.f * alpha, false);
      op += n * 4;
    } else if (kind == 5) {
      c.text((const char*)op + 4, n, point(op), third / 10.f * s, colour, alpha);
      op += 4 + n;
    } else {
      float rx = read16(op + 4) / 10.f * s, ry = read16(op + 6) / 10.f * s;
      if (kind == 2) c.ring(point(op), rx, third / 10.f * s, colour, alpha);
      else c.oval(point(op), rx, ry, colour, alpha);
      op += 8;
    }
  }
}

void Picture::timer(uint32_t left) {
  timer_ = left ? now_ + left : 0;
  if (left && !timer_) timer_ = 1;  // 0 means none
}

// Big in place of a caption that says no more than this does, or else small in the corner.
void Picture::countdown(Canvas& c) const {
  int32_t left = timer_ - now_;
  int s = left > 0 ? (left + 999) / 1000 : 0;
  char clock[16];
  if (s >= 3600) snprintf(clock, sizeof clock, "%d:%02d:%02d", s / 3600, s / 60 % 60, s % 60);
  else snprintf(clock, sizeof clock, "%d:%02d", s / 60, s % 60);
  uint32_t colour = s <= 10 ? TOY : INK;
  if (timer_alone()) c.text(clock, strlen(clock), { WIDTH / 2.f, HEIGHT - fit(16, 12) }, fit(46, 34), colour);
  else if (now_ >= volume_until_ && now_ >= battery_until_) c.text(clock, strlen(clock), { WIDTH - fit(66, 50) - (muted_ ? 44 : 0), 36 }, fit(26, 21), colour);
}

// Centred words ending at `bottom`, wrapped to at most `most` lines.
void Picture::words(Canvas& c, const char* s, float bottom, float size, uint32_t colour, int most) const {
  const char* start[8];
  int length[8], count = 0;
  while (*s && count < most) {
    while (*s == ' ') s++;
    const char *end = s, *fits = s;
    while (true) {
      while (*end && *end != ' ' && *end != '\n') end++;
      if (text_width(s, end - s, size) > WIDTH - fit(36, 20) && fits > s) break;
      fits = end;
      if (!*end || *end == '\n') break;
      end++;
    }
    start[count] = s; length[count++] = fits - s;
    s = *fits == '\n' ? fits + 1 : fits;
  }
  for (int i = 0; i < count; i++) c.text(start[i], length[i], { WIDTH / 2.f, bottom - (count - 1 - i) * size * 1.25f }, size, colour);
}

void Picture::choices(Canvas& c, const char* no, const char* yes) const {
  c.round(LATER_X, BUTTON_Y, BUTTON_W, BUTTON_H, 18, 0x2a3a34);
  c.round(UPDATE_X, BUTTON_Y, BUTTON_W, BUTTON_H, 18, mood_);
  c.text(no, strlen(no), { LATER_X + BUTTON_W / 2, BUTTON_Y + fit(42, 36) }, fit(24, 20), INK);
  c.text(yes, strlen(yes), { UPDATE_X + BUTTON_W / 2, BUTTON_Y + fit(42, 36) }, fit(24, 20), DARK);
}

void Picture::draw(Canvas& c, const uint8_t* rings) const {
  const uint8_t* ring = rings + c.left * HEIGHT;
  uint16_t* pixel = c.pixels;
  for (int x = c.left; x < c.right; x++) for (int y = 0; y < HEIGHT; y++) *pixel++ = shades_[(x & 3) * 4 + (y & 3)][*ring++];

  if (updating_ >= 0) {
    char title[48], number[8];
    snprintf(title, sizeof title, "Updating to %s", offered_);
    snprintf(number, sizeof number, "%d%%", updating_);
    words(c, title, fit(80, 60), fit(28, 22), mood_, 1);
    const float left = fit(60, 30), top = fit(130, 96), wide = WIDTH - 2 * left;
    c.round(left, top, wide, 26, 13, 0x2a3a34);
    if (updating_) c.round(left, top, fmaxf(26, wide * updating_ / 100), 26, 13, mood_);
    words(c, number, fit(194, 154), fit(24, 20), INK, 1);
    words(c, "I'll restart by myself when it's done", fit(260, 208), fit(21, 15), DIM, 2);
    return;
  }
  if (asking_) {
    char title[48];
    snprintf(title, sizeof title, "boB %s is ready", offered_);
    words(c, title, fit(66, 46), fit(30, 24), mood_, 1);
    words(c, "This box has " VERSION ". Update it now?", fit(122, 82), fit(22, 16), INK, 2);
    words(c, "It takes about a minute, and I can't hear you until it's done", fit(184, 136), fit(18, 14), DIM, 2);
    return choices(c, "Later", "Update");
  }
  if (message_[0]) {
    words(c, title_, fit(52, 40), fit(28, 21), mood_, 1);
    const char* s = message_;
    for (float y = fit(100, 78); *s && y < HEIGHT; y += fit(30, 25)) {
      const char* end = strchr(s, '\n');
      int n = end ? end - s : strlen(s);
      if (*s == 1) { y += fit(14, 9); c.text(s + 1, n - 1, { WIDTH / 2.f, y }, fit(40, 30), TOY); }  // something to type over: big
      else c.text(s, n, { WIDTH / 2.f, y }, fit(20, 14.5f), INK);
      s += n + (end ? 1 : 0);
    }
    return;
  }

  if (bedtime_) {
    words(c, "Time for bed?", fit(66, 46), fit(30, 24), mood_, 1);
    words(c, counting() ? "A timer is running, and I won't ring here while I sleep" : "I can't hear you or ring here while I sleep", fit(140, 102), fit(22, 16), INK, 2);
    words(c, "Tap the screen to wake me", fit(188, 142), fit(18, 14), DIM, 2);
    return choices(c, "Stay up", "Sleep");
  }

  float k = show_;
  Place all = place(SIZE, 0, TOP), head = within(all, place(1 - .6f * k, 75 * k, 2 * k));
  expression(c, head);
  if (data_) stage(c, all);
  if (face_ == SLEEPY && !data_) for (int i = 0; i < 2; i++) {
    float u = fmodf(now_ / 3000.f + 1 - i / 3.f, 1);
    c.text("z", 1, all.on(202 + 18 * i, 40 - 16 * i + 8 - 18 * u), (20 - 6 * i) * SIZE, mood_, u < .5f ? u * 2 : 2 - u * 2);
  }

  const char* say = !online_ ? (offline_[0] ? offline_ : "looking for my brain…") : state_ == LISTENING ? "I'm listening…" : now_ < note_until_ && note_[0] ? note_ : caption_;
  if (counting()) countdown(c);
  if (!counting() || !timer_alone()) words(c, say, HEIGHT - fit(16, 12), fit(21, 17), INK, SMALL && !data_ ? 3 : 2);

  if (state_ == LISTENING) {
    float a = .55f + .45f * sinf(now_ / 160.f);
    for (int i = 0; i < 4; i++) {
      Point corner[] = { { 4, 4 }, { WIDTH - 4, 4 }, { WIDTH - 4, HEIGHT - 4 }, { 4, HEIGHT - 4 }, { 4, 4 } };
      c.line(corner[i], corner[i + 1], 6, RED, a);
    }
  }
  if (offered_[0] && online_) {
    c.oval({ 30, 30 }, 17, 17, mood_);
    Point down[] = { { 23, 31 }, { 30, 38 }, { 37, 31 } };
    c.line({ 30, 21 }, { 30, 37 }, 3.5f, DARK);
    c.lines(down, 3, 3.5f, DARK);
  }
  if (moon_ && state_ == IDLE) {
    c.oval({ 30, moon_y() }, 17, 17, 0x2a3a34);
    c.oval({ 29, moon_y() }, 9, 9, INK);
    c.oval({ 34, moon_y() - 3 }, 8, 8, 0x2a3a34);
  }
  if (muted_) {
    c.round(WIDTH - 34, 14, 12, 20, 6, DIM);
    c.line({ WIDTH - 28, 38 }, { WIDTH - 28, 44 }, 3, DIM);
    c.line({ WIDTH - 42, 12 }, { WIDTH - 14, 44 }, 4, RED);
  }
  if (now_ < volume_until_) {
    const float left = fit(90, 60), wide = WIDTH - 2 * left;
    c.round(left, 18, wide, 14, 7, 0x2a3a34);
    if (volume_ > 0) c.round(left, 18, fmaxf(14, wide * volume_ / 100), 14, 7, mood_);
  } else if (now_ < battery_until_) {
    char number[8];
    const float left = WIDTH / 2.f - 68;
    snprintf(number, sizeof number, "%d%%", battery_);
    c.round(left, 12, 64, 30, 7, DIM);
    c.round(left + 62, 21, 8, 12, 3, DIM);
    c.round(left + 3, 15, 58, 24, 5, DARK);
    if (battery_ > 0) c.round(left + 6, 18, fmaxf(6, 52 * battery_ / 100.f), 18, 3, battery_ <= 20 ? RED : 0x58c98b);
    c.text(number, strlen(number), { left + 106, 34 }, 21, INK);
  }
}
