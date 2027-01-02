# boB's desk box

The program for Freenove's black ESP32-S3 displays (with microphone and speaker): the 3.5" FNK0104N, and the 2.8" FNK0104B or, without
touch, FNK0104A. It sends sound and taps to boB's
server, plays what comes back and draws boB. What he does is decided by `buddy/box.py` on the server, so most changes don't
need the box reloaded.

**Installing it:** see [INSTALL.md](INSTALL.md). It only takes a web browser.

**Using it.** Say "Hey Bob" or tap the screen. When he asks you something,
just answer: he listens for six seconds. Tap to stop him talking. Slide up or down for volume, or change it in boB's settings, under Devices. Hold for one second to switch
the microphone off or on. Hold the BOOT button for three seconds to change the Wi-Fi, address or key (or the screen for six, while
there's no connection). If nobody uses the setup page for three minutes, the box carries on with its old settings.

While the microphone is on, its sound goes to your boB server all the time, which listens for "Hey Bob". Nothing is recorded.
The Wi-Fi password and device key are stored unencrypted on the box: if you lose it, remove its key in boB's settings.

**Screen:** it dims after 10 minutes without anyone needing boB and goes off after an hour, though he keeps listening. "Hey Bob", a tap, an alarm
or news lights it up; while it's off, the first tap does nothing else. In boB's settings, under Devices, you can change that and the brightness for
each box. While a timer runs, the screen stays on and shows the time left. It also lights up when it can't reach boB for a minute.

**Sleep:** the Sleep button in boB's settings, under Devices, or the moon in the corner of the screen, which you can switch on there under Screen. The screen,
microphone, speaker and Wi-Fi are off then, so the box uses much less power, but it can't hear you, ring alarms or update. A tap on the screen or a short press of BOOT wakes
it (only BOOT on a board without touch), and so does turning its power off and on. With a battery in it, pulling the USB plug isn't enough for that.

**Battery:** ask "how's your battery?", or look in boB's settings under Devices. The level is worked out from the voltage, so it's rough.
The board can't tell when it's plugged in: the level reads high while it is, even with no battery.

**More than one box:** give each its own key in boB's settings. When several hear the same "Hey Bob", the one that hears you loudest
answers and the others stay quiet. Alarms ring on all of them, and stopping one stops them all.

**Kinds of box.** Each has its own section in `platformio.ini` and its own files in a release. Loading one kind's file onto another leaves
its screen dark, but does no harm: load the right one. (3-5in means 3.5", as names can't have dots.)

| | |
|---|---|
| `freenove_esp32-s3_black_3-5in` | FNK0104N |
| `freenove_esp32-s3_black_2-8in` | FNK0104B, and FNK0104A without touch: there, a short press of BOOT is the tap |

Another kind needs its pins in `src/board.cpp`, its screen's start-up in a file like `src/screen_ili9341.h`, its size in `src/draw.h`, its
touch chip in `src/touch.h`, and its name in `MODELS` in `buddy/firmware.py`.

**Building** (needs [PlatformIO](https://platformio.org)): `cd box && pio run`. The complete file to load, at address 0x0, is
`.pio/build/BOARD/firmware.factory.bin`. `box/tools/release.sh` builds it too, and makes the files for a release. With the box plugged into the same computer, `pio run -e BOARD -t upload` does both.
Loading the complete file erases the box's settings; loading the `update` file from a release at 0xe000, or using `pio run -t upload`, keeps them.

**Version:** the box and the server share one number, shown on the box for a few seconds when it first connects, and on its setup screen.
If they differ, Settings > Devices says so. An admin can send the server's version there, to one box or to all, and then the box asks on its
screen whether to update. **Update** loads the server's version over Wi-Fi,
which takes about a minute and keeps the box's settings. **Later** leaves an arrow in the corner to tap when it suits you. A short press of BOOT does the same as tapping Update.
Ticking **Emergency: update without asking** in Settings before sending skips the question once, for boxes that have 0.9.2.1 or later: the box loads it as soon as nobody is talking to it and no timer is running. The box keeps its old program until the new one has reached boB, and goes back to it if that doesn't happen within 5 minutes.
A box older than 0.7 has to be updated by USB. A box trusts its server for this, so use an https:// address if others use your network. For a new version, see
"Versions" in the main [README](../README.md).

**After changing `buddy/show.js`:** `node box/tools/make_show.js` records the scenes again for the box.

**Seeing the screen without a box:**

    g++ -std=c++17 -O2 -o shot box/test/shot.cpp box/src/draw.cpp box/src/picture.cpp
    ./shot out.ppm happy talking "Click." buddy/show/dance.bin 4

**Trying the touch code without a box:** `g++ -std=c++17 -o touch box/test/touch.cpp && ./touch`

**Trying when the light goes off, without a box:** `g++ -std=c++17 -o light box/test/light.cpp && ./light`

**Messages**, over one WebSocket at `/api/v1/box`:

| From the box | |
|---|---|
| binary | 80 ms of microphone sound: 16 kHz, 16-bit, mono |
| `{"t":"tap"}`, `{"t":"muted"}` | touched; microphone switched off |
| `{"t":"volume"}` `percent` | the volume was changed on the box |
| `{"t":"sleep"}` | going to sleep; it connects again when it's woken |
| `{"t":"hello"}` `model` `version` `updates` `sleeps` `volume` `touch` `why` | just connected; which kind of box, whether it can update over Wi-Fi and go to sleep, its volume, how many fingers its screen can follow, and why it last started |
| `{"t":"update"}`, `{"t":"failed"}` `why` | Update was tapped, or `now` was true; it didn't work |
| `{"t":"battery"}` `mv` | battery voltage in millivolts, on connecting and every 30 seconds |

| To the box | |
|---|---|
| binary `A`... | sound to play, same format |
| binary `S`... | part of the scene announced last |
| binary `F`... | part of the new program |
| `offer` `version` `now` | another version was sent to this box: ask whether to update, or with `now` do it once nobody needs boB |
| `update` `size` `model` | the new program is coming, for this kind of box |
| `hello` `gain` | connected; microphone gain, 0 to 7 |
| `face` `face` `caption` | how boB looks |
| `state` `state` `note` | `idle`, `listening`, `working` or `talking`; something to show for a moment |
| `timer` `left` | count down this many milliseconds; 0 for no timer |
| `volume` `percent` | change the volume, 0 to 100 |
| `sleep` | go to sleep until someone touches it |
| `light` `idle` `bright` `moon` `show` | what the screen does when idle (`dim-off`, `dim`, `off` or `on`), its brightness in percent, whether to show the sleep button, and whether to light up now to show it |
| `battery` `percent` | show the battery gauge for a moment |
| `scene` `scene` `size`, `end` | a stick figure scene is coming; stop it |
| `hush` | throw away waiting sound |

**Scene files** (`buddy/show/*.bin`): version 1, frames per second, flags (1 loops, 2 may stand lower without a caption), 0; then for
each frame its length (2 bytes), where boB looks (1), and shapes: kind (1 lines, 2 ring, 3 oval, 4 see-through fill, 5 text), colour,
width or size in tenths (opacity for a fill), count, then coordinates in tenths as 16-bit numbers.

The pins and the screen's start-up settings come from [Freenove's samples](https://github.com/Freenove/Freenove_ESP32_S3_Display).
