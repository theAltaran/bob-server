// Drawing with smooth edges, one strip of the screen at a time. Nothing here depends on the hardware.
#pragma once
#include <stdint.h>

#ifdef BOARD_FREENOVE_2_8
static const int WIDTH = 320, HEIGHT = 240;
#else
static const int WIDTH = 480, HEIGHT = 320;
#endif

struct Point { float x, y; };
struct Place {  // where drawing coordinates land on the screen: scaled, turned, then moved
  float a, b, c, d, x, y;
  Point on(float px, float py) const { return { a * px + c * py + x, b * px + d * py + y }; }
  float scale() const;
};
Place place(float scale, float x, float y, float turn = 0, float aboutX = 0, float aboutY = 0);
Place within(const Place& outer, const Place& inner);

uint32_t mix(uint32_t from, uint32_t to, float amount);

// The panel is built upright, so a strip is some whole columns of the picture, each stored bottom to top.
class Canvas {
 public:
  uint16_t* pixels;
  int left, right;  // columns left <= x < right
  void line(Point from, Point to, float width, uint32_t colour, float alpha = 1);
  void lines(const Point* points, int count, float width, uint32_t colour, float alpha = 1);
  void oval(Point at, float rx, float ry, uint32_t colour, float alpha = 1);
  void ring(Point at, float r, float width, uint32_t colour, float alpha = 1);
  void fill(const Point* points, int count, uint32_t colour, float alpha = 1, bool smooth = true);
  void path(const char* d, const Place& where, float width, uint32_t colour);  // an SVG path (M L H V Q T Z). width 0 fills it
  void text(const char* s, int bytes, Point middle, float size, uint32_t colour, float alpha = 1);  // middle of the baseline
  void round(float x, float y, float w, float h, float r, uint32_t colour, float alpha = 1);
 private:
  void dot(int x, int y, uint32_t colour, float cover);
};

float text_width(const char* s, int bytes, float size);
