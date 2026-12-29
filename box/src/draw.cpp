#include "draw.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "font.h"

static float clamp(float x, float a = 0, float b = 1) { return x < a ? a : x > b ? b : x; }
static int lower(float x) { return (int)floorf(x); }

float Place::scale() const { return sqrtf(fabsf(a * d - b * c)); }

Place place(float s, float x, float y, float turn, float ax, float ay) {
  float c = cosf(turn), n = sinf(turn);
  Place p = { s * c, s * n, -s * n, s * c, 0, 0 };
  p.x = x + s * (ax - c * ax + n * ay);
  p.y = y + s * (ay - n * ax - c * ay);
  return p;
}

Place within(const Place& o, const Place& i) {
  Point at = o.on(i.x, i.y);
  return { o.a * i.a + o.c * i.b, o.b * i.a + o.d * i.b, o.a * i.c + o.c * i.d, o.b * i.c + o.d * i.d, at.x, at.y };
}

uint32_t mix(uint32_t p, uint32_t q, float u) {
  uint32_t out = 0;
  for (int s = 0; s < 24; s += 8) {
    float a = (p >> s) & 255, b = (q >> s) & 255;
    out |= (uint32_t)(a + (b - a) * clamp(u) + .5f) << s;
  }
  return out;
}

inline void Canvas::dot(int x, int y, uint32_t colour, float cover) {
  int k = (int)(cover * 32 + .5f);
  if (k <= 0) return;
  uint16_t& p = pixels[(x - left) * HEIGHT + HEIGHT - 1 - y];
  int r = (colour >> 19) & 31, g = (colour >> 10) & 63, b = (colour >> 3) & 31;
  if (k < 32) {
    int r0 = p >> 11, g0 = (p >> 5) & 63, b0 = p & 31;
    r = r0 + ((r - r0) * k + 16) / 32; g = g0 + ((g - g0) * k + 16) / 32; b = b0 + ((b - b0) * k + 16) / 32;
  }
  p = r << 11 | g << 5 | b;
}

void Canvas::line(Point p, Point q, float width, uint32_t colour, float alpha) {
  float r = width / 2 + .5f, dx = q.x - p.x, dy = q.y - p.y, len2 = dx * dx + dy * dy;
  int x0 = lower(fminf(p.x, q.x) - r), x1 = lower(fmaxf(p.x, q.x) + r) + 1;
  if (x0 < left) x0 = left;
  if (x1 > right) x1 = right;
  for (int x = x0; x < x1; x++) {
    // Only the part of this column the line can touch.
    float ya = p.y, yb = q.y, px = x + .5f;
    if (fabsf(dx) > .01f) {
      float u = clamp((px - r - p.x) / dx), v = clamp((px + r - p.x) / dx);
      ya = p.y + dy * u; yb = p.y + dy * v;
    }
    int y0 = lower(fminf(ya, yb) - r), y1 = lower(fmaxf(ya, yb) + r) + 1;
    if (y0 < 0) y0 = 0;
    if (y1 > HEIGHT) y1 = HEIGHT;
    for (int y = y0; y < y1; y++) {
      float ex = px - p.x, ey = y + .5f - p.y, u = len2 > 0 ? clamp((ex * dx + ey * dy) / len2) : 0;
      ex -= dx * u; ey -= dy * u;
      float far2 = ex * ex + ey * ey;
      if (far2 >= r * r) continue;
      float in = r - 1;
      dot(x, y, colour, (in > 0 && far2 <= in * in ? 1 : r - sqrtf(far2)) * alpha);
    }
  }
}

void Canvas::lines(const Point* p, int n, float width, uint32_t colour, float alpha) {
  for (int i = 1; i < n; i++) line(p[i - 1], p[i], width, colour, alpha);
}

void Canvas::oval(Point at, float rx, float ry, uint32_t colour, float alpha) {
  if (rx < .3f || ry < .3f) return;
  int x0 = lower(at.x - rx - 1), x1 = lower(at.x + rx + 1) + 1, y0 = lower(at.y - ry - 1), y1 = lower(at.y + ry + 1) + 1;
  if (x0 < left) x0 = left;
  if (x1 > right) x1 = right;
  if (y0 < 0) y0 = 0;
  if (y1 > HEIGHT) y1 = HEIGHT;
  for (int x = x0; x < x1; x++) for (int y = y0; y < y1; y++) {
    float u = (x + .5f - at.x) / rx, v = (y + .5f - at.y) / ry, k = sqrtf(u * u + v * v);
    float slope = sqrtf(u * u / (rx * rx) + v * v / (ry * ry)), away = slope > 0 ? k * (k - 1) / slope : -1;
    dot(x, y, colour, clamp(.5f - away) * alpha);
  }
}

void Canvas::ring(Point at, float r, float width, uint32_t colour, float alpha) {
  float out = r + width / 2 + 1;
  int x0 = lower(at.x - out), x1 = lower(at.x + out) + 1, y0 = lower(at.y - out), y1 = lower(at.y + out) + 1;
  if (x0 < left) x0 = left;
  if (x1 > right) x1 = right;
  if (y0 < 0) y0 = 0;
  if (y1 > HEIGHT) y1 = HEIGHT;
  for (int x = x0; x < x1; x++) for (int y = y0; y < y1; y++) {
    float u = x + .5f - at.x, v = y + .5f - at.y;
    dot(x, y, colour, clamp(width / 2 + .5f - fabsf(sqrtf(u * u + v * v) - r)) * alpha);
  }
}

void Canvas::fill(const Point* p, int n, uint32_t colour, float alpha, bool smooth) {
  for (int x = left; x < right; x++) {
    float cross[16], px = x + .5f;
    int found = 0;
    for (int i = 0; i < n; i++) {
      Point a = p[i], b = p[(i + 1) % n];
      if ((a.x <= px) != (b.x <= px) && found < 16) cross[found++] = a.y + (b.y - a.y) * (px - a.x) / (b.x - a.x);
    }
    for (int i = 1; i < found; i++) for (int j = i; j && cross[j] < cross[j - 1]; j--) { float t = cross[j]; cross[j] = cross[j - 1]; cross[j - 1] = t; }
    for (int i = 0; i + 1 < found; i += 2) {
      int y0 = lower(cross[i] + .5f), y1 = lower(cross[i + 1] + .5f);
      if (y0 < 0) y0 = 0;
      if (y1 > HEIGHT) y1 = HEIGHT;
      for (int y = y0; y < y1; y++) dot(x, y, colour, alpha);
    }
  }
  if (smooth) for (int i = 0; i < n; i++) line(p[i], p[(i + 1) % n], 1, colour, alpha);
}

void Canvas::path(const char* d, const Place& where, float width, uint32_t colour) {
  Point pts[64];
  int n = 0;
  float x = 0, y = 0, cx = 0, cy = 0;
  char op = 0;
  width *= where.scale();
  auto number = [&] { while (*d == ' ') d++; char* end; float v = strtof(d, &end); d = end; return v; };
  auto put = [&](float px, float py) { if (n < 64) pts[n++] = where.on(px, py); };
  auto finish = [&] { if (n > 1) { if (width > 0) lines(pts, n, width, colour); else fill(pts, n, colour); } n = 0; };
  while (*d) {
    if (*d == ' ') { d++; continue; }
    if (*d >= 'A' && *d <= 'Z') op = *d++;
    if (op == 'Z') { if (n && n < 64) { pts[n] = pts[0]; n++; } continue; }
    if (op == 'Q' || op == 'T') {
      if (op == 'Q') { cx = number(); cy = number(); } else { cx = 2 * x - cx; cy = 2 * y - cy; }
      float ex = number(), ey = number();
      for (int i = 1; i <= 10; i++) { float u = i / 10.f, v = 1 - u; put(v * v * x + 2 * v * u * cx + u * u * ex, v * v * y + 2 * v * u * cy + u * u * ey); }
      x = ex; y = ey;
      continue;
    }
    if (op == 'M') { finish(); x = number(); y = number(); op = 'L'; }
    else if (op == 'H') x = number();
    else if (op == 'V') y = number();
    else if (op == 'L') { x = number(); y = number(); }
    else return;  // not a path we can draw
    put(x, y);
  }
  finish();
}

void Canvas::round(float x, float y, float w, float h, float r, uint32_t colour, float alpha) {
  int x0 = lower(x), x1 = lower(x + w) + 1, y0 = lower(y), y1 = lower(y + h) + 1;
  if (x0 < left) x0 = left;
  if (x1 > right) x1 = right;
  if (y0 < 0) y0 = 0;
  if (y1 > HEIGHT) y1 = HEIGHT;
  for (int i = x0; i < x1; i++) for (int j = y0; j < y1; j++) {
    float u = fmaxf(fabsf(i + .5f - x - w / 2) - w / 2 + r, 0), v = fmaxf(fabsf(j + .5f - y - h / 2) - h / 2 + r, 0);
    dot(i, j, colour, clamp(r + .5f - sqrtf(u * u + v * v)) * alpha);
  }
}

// --- text ---

static uint32_t next_char(const char*& s, const char* end) {
  uint8_t c = *s++;
  int more = c >= 0xF0 ? 3 : c >= 0xE0 ? 2 : c >= 0xC0 ? 1 : 0;
  uint32_t code = more == 3 ? c & 7 : more == 2 ? c & 15 : more == 1 ? c & 31 : c;
  while (more-- && s < end) code = code << 6 | (*s++ & 63);
  return code;
}

static const Glyph* glyph(uint32_t code) {  // null for emoji and anything else we don't have: left out
  int a = 0, b = sizeof GLYPHS / sizeof *GLYPHS - 1;
  while (a <= b) {
    int m = (a + b) / 2;
    if (GLYPHS[m].code == code) return &GLYPHS[m];
    if (GLYPHS[m].code < code) a = m + 1; else b = m - 1;
  }
  return nullptr;
}

float text_width(const char* s, int bytes, float size) {
  float w = 0;
  for (const char* end = s + bytes; s < end;) if (const Glyph* g = glyph(next_char(s, end))) w += g->advance;
  return w / 8 * size / FONT_SIZE;
}

void Canvas::text(const char* s, int bytes, Point at, float size, uint32_t colour, float alpha) {
  float k = size / FONT_SIZE, pen = at.x - text_width(s, bytes, size) / 2;
  for (const char* end = s + bytes; s < end;) {
    const Glyph* g = glyph(next_char(s, end));
    if (!g) continue;
    float gx = pen + g->x * k, gy = at.y + g->y * k;
    pen += g->advance / 8.f * k;
    int x0 = lower(gx - k), x1 = lower(gx + (g->w + 1) * k) + 1, y0 = lower(gy - k), y1 = lower(gy + (g->h + 1) * k) + 1;
    if (x0 < left) x0 = left;
    if (x1 > right) x1 = right;
    if (y0 < 0) y0 = 0;
    if (y1 > HEIGHT) y1 = HEIGHT;
    auto shade = [&](int i, int j) -> int {
      if (i < 0 || j < 0 || i >= g->w || j >= g->h) return 0;
      int n = j * g->w + i;
      return (GLYPH_PIXELS[g->at + n / 2] >> (n % 2 * 4)) & 15;
    };
    for (int x = x0; x < x1; x++) for (int y = y0; y < y1; y++) {
      float u = (x + .5f - gx) / k - .5f, v = (y + .5f - gy) / k - .5f;
      int i = lower(u), j = lower(v);
      u -= i; v -= j;
      float in = (shade(i, j) * (1 - u) + shade(i + 1, j) * u) * (1 - v) + (shade(i, j + 1) * (1 - u) + shade(i + 1, j + 1) * u) * v;
      dot(x, y, colour, in / 15 * alpha);
    }
  }
}
