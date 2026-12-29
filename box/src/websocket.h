// Just enough WebSocket for one connection to boB's server. Nothing here depends on the hardware.
#pragma once
#include <stddef.h>
#include <stdint.h>
#include <string.h>

// Wraps `size` bytes at out + 8 as a message. Returns where it starts; `total` is its length.
inline uint8_t* ws_wrap(uint8_t* out, size_t size, uint8_t kind, uint32_t mask, size_t& total) {
  uint8_t *body = out + 8, *head = size < 126 ? out + 2 : out;
  head[0] = 0x80 | kind;
  if (size < 126) head[1] = 0x80 | size;
  else { head[1] = 0x80 | 126; head[2] = size >> 8; head[3] = size & 255; }
  uint8_t* key = body - 4;
  memcpy(key, &mask, 4);
  for (size_t i = 0; i < size; i++) body[i] ^= key[i & 3];
  total = body + size - head;
  return head;
}

class WsReader {
 public:
  static const size_t MOST = 8192;
  void reset() { have_ = 0; }
  // Calls each(kind, data, size) for every whole message. False if the other side is talking nonsense.
  template <class F> bool feed(const uint8_t* data, size_t size, F each) {
    while (size) {
      size_t need = wants(), n = need - have_ < size ? need - have_ : size;
      memcpy(buffer_ + have_, data, n);
      have_ += n; data += n; size -= n;
      // Check the size as soon as it's known, before making room for anything.
      if (have_ == 2 && (!(buffer_[0] & 0x80) || buffer_[1] > 126)) return false;  // our server sends neither pieces, masks nor huge messages
      if (have_ == 4 && buffer_[1] == 126 && body() > MOST) return false;
      if (have_ < wants()) continue;
      size_t head = (buffer_[1] & 127) == 126 ? 4 : 2, length = body();
      buffer_[head + length] = 0;  // so text can be used as a string
      have_ = 0;
      each(buffer_[0] & 15, buffer_ + head, length);
    }
    return true;
  }

 private:
  size_t body() const { return (buffer_[1] & 127) == 126 ? buffer_[2] << 8 | buffer_[3] : buffer_[1] & 127; }
  size_t wants() const {
    if (have_ < 2) return 2;
    if ((buffer_[1] & 127) == 126) return have_ < 4 ? 4 : 4 + body();
    return 2 + body();
  }
  uint8_t buffer_[MOST + 5];
  size_t have_ = 0;
};
