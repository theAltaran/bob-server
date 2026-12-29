// The Freenove FNK0104N's hardware: screen, touch, sound chip. Pins are from Freenove's samples for this board.
#pragma once
#include <stddef.h>
#include <stdint.h>

namespace board {
bool begin();  // false if the sound chip doesn't answer

// Screen. Pixels are whole columns of the picture, bottom to top, as draw.h makes them. Strips must be sent in order.
void frame_start();
void frame_send(uint16_t* pixels, int columns);  // changes them. Returns before they're all sent; next call waits
uint16_t* strip(int which);  // two buffers of STRIP columns to take turns with
static const int STRIP = 24;
void turned(bool upside_down);
bool turned();

bool touch(int& x, int& y);
int touch_points();  // how many fingers it can follow, 0 if the touch chip hasn't answered

int battery();  // millivolts. About 4200 on USB power without a battery

// Sound: 16 kHz, 16-bit, one channel, both directions at once.
size_t hear(uint8_t* data, size_t size);  // waits for it
void say(const uint8_t* data, size_t size);  // waits for room
void amplifier(bool on);
void volume(int percent);
void gain(int steps);  // microphone, 6 dB each, 0 to 7
}
