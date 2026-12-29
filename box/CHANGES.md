# Box revisions

The box shows its revision for a few seconds when it first connects, and on the setup screen. The server logs it each time the
box connects. It is set in `src/revision.h`. Revision 1 doesn't say what it is.

**6**
- Measures its battery and tells the server, every 30 seconds. Shows a gauge when you ask about it.

**5**
- Says which kind of box it is, on the setup page and to the server. This one is `freenove_esp32-s3_black_3-5in`.

**4**
- A tap stops boB talking, or an alarm, while the microphone is off too.

**3**
- Shows its revision.

**2**
- Holding the screen opens setup only while there's no connection to boB. Holding BOOT for 3 seconds always does.
- A failed touch reading counts as not touched.
- Leaves setup by itself after 3 minutes if nobody joins and there are saved settings.
- Tells the server its revision and why it last started.
- `https://` can be left off a domain name in setup.

**1**
- First version.
