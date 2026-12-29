"""Makes box/src/font.h from DejaVu Sans Bold: python box/tools/make_font.py (needs Pillow)."""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SIZE = 28
FONT = sys.argv[1] if len(sys.argv) > 1 else "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
CHARS = sorted({*map(chr, range(32, 127)), *map(chr, range(0xA1, 0x180)), *"–—‘’“”•…♪✶✓✗→€™"} - {"\xad"})
font = ImageFont.truetype(FONT, SIZE)
data, table = bytearray(), []
for ch in CHARS:
    x0, y0, x1, y1 = font.getbbox(ch, anchor="ls")
    w, h = max(0, x1 - x0), max(0, y1 - y0)
    im = Image.new("L", (max(1, w), max(1, h)))
    ImageDraw.Draw(im).text((-x0, -y0), ch, font=font, fill=255, anchor="ls")
    table.append(f"{{{ord(ch)},{len(data)},{w},{h},{x0},{y0},{round(font.getlength(ch) * 8)}}}")
    px = [p >> 4 for p in im.tobytes()] if w and h else []
    data += bytes(a | b << 4 for a, b in zip(px[::2], [*px[1::2], 0]))
out = Path(__file__).parent.parent / "src/font.h"
rows = "\n".join(",".join(map(str, data[i:i + 40])) + "," for i in range(0, len(data), 40))
out.write_text(f"""// Made by tools/make_font.py from DejaVu Sans Bold (free licence: https://dejavu-fonts.github.io/License.html).
#pragma once
#include <stdint.h>
struct Glyph {{ uint16_t code; uint32_t at; uint8_t w, h; int8_t x, y; uint16_t advance; }};  // advance in eighths of a pixel
static const int FONT_SIZE = {SIZE};
static const Glyph GLYPHS[] = {{{",".join(table)}}};
static const uint8_t GLYPH_PIXELS[] = {{  // 4 bits each
{rows}
}};
""")
print(len(CHARS), "characters,", len(data), "bytes")
