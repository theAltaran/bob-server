# bob-server

<img src="docs/desk-box.gif" width="512" alt="boB's face on a desk box, with three stick figures dancing below it">

boB as a web page on a home server: chat, memory, reminders and lists. Python, using a local Ollama model or OpenAI, with a built-in
voice (Piper, on the processor). Each person picks a voice, a personality and their time zone in Settings.
It listens with Whisper, also on the processor. The microphone needs an https:// address.
`wake/` holds the "Hey Bob" and "stop" models.

The code and settings (`.env`) are in this folder. The memory, `buddy.db`, is in `DATA_DIR`:
which you set in `.env`.

    docker compose up -d --build     # start, or apply code changes
    docker compose logs -f           # watch the log
    docker compose down              # stop

**Moving it:** run `docker compose down`, copy this folder (including the hidden `.env`) and the `DATA_DIR`
folder to a machine with Docker, set `DATA_DIR` to its new place, and start it. The data must be owned by user 1000. If Ollama moves too, change its address in Settings > AI.

**Home Assistant.** Each person connects their own under Settings > Home Assistant, if an admin lets them use it: its address, and
preferably a non-admin user's long-lived token. In Home Assistant, expose devices under Settings > Voice assistants > Expose.
The token is stored unencrypted in the memory file in `DATA_DIR`, and is never shown again or sent to a browser.

**The AI.** An admin sets it up in Settings > AI, and picks the default with Active. Once both kinds are set up, everyone else can pick between them on their Main tab, so with an
OpenAI key saved anyone here can spend on it. The two are Ollama (its address as seen from inside the container, so not 127.0.0.1, and a model
it has already pulled) or OpenAI (an API key and a model). A new choice is tried before it's saved, and the lists of models are updated once a day. With OpenAI, the text of what people say, recent chat
and what boB remembers about them is sent there; sound never is. The key is stored unencrypted in the memory file in `DATA_DIR`, and is
never shown again or sent to a browser.

**The weather** comes from [Pirate Weather](https://pirateweather.net), switched on in Settings on the Main tab. One key, from an admin, serves everyone;
each person has their own US zip code. The zip code is looked up once, at zippopotam.us, and Pirate Weather gets a location rounded to about a kilometer.
The key is stored unencrypted in the memory file, and is never shown again.

**Personalities** are in `buddy/personality.py`: add a line there for a new one. **Voices** are [Piper](https://huggingface.co/rhasspy/piper-voices)
models: add one to the `Dockerfile`, and its name to `LABELS` in `buddy/voice.py`. Alba is CC BY 4.0, Cori is CC BY 4.0 and the Northern
English man is CC BY-SA 4.0; check a voice's `MODEL_CARD` before adding it.

Behind a reverse proxy, list your domains in `BUDDY_DOMAINS` in `.env`.

**Accounts.** The first time, open the page and enter the setup code from boB's log to make the admin account
(`docker compose logs bob | grep "setup code"`). It keeps everything boB remembered before there were accounts; a copy of the
old memory is saved beside it as `buddy-before-accounts.db`. Add people under Settings > People and tick what each may use.
Everyone has their own chat, memory, reminders and lists. New kinds of permission go in `PERMISSIONS` in `buddy/accounts.py`.

An admin can also show a Sign up button on the sign-in page, under People. It's off until you switch it on, and it needs email. New people can chat, and
nothing else until you tick it.

**Email and codes.** Once an admin sets up a mail server under Connections, everyone can confirm their address on the Main tab. After that, "Forgot password?" on
the sign-in page emails them a code. Signing in on a new browser or phone also takes a code, for everyone, unless an admin
switches that off under People: then each person chooses for themselves. A browser
that has shown a code isn't asked again for as long as it's used every 90 days. Desk boxes use their own keys, and aren't asked.

If email is broken: `docker compose exec bob python -m buddy reset-password NAME` sets a new password, and `docker compose exec bob python -m buddy codes-off`
switches codes off for everyone.

**Wrong passwords.** After ten wrong passwords or codes within an hour, an address can't sign in for an hour, and four times as long each next time. Admins can
unblock it under People. Addresses on your own network are never blocked. Behind a proxy, boB takes the visitor's address from `X-Real-IP`, so the proxy has to
send the real one. With Nginx Proxy Manager behind Cloudflare, put this in the proxy host's Advanced tab: `real_ip_header CF-Connecting-IP;`

Sign in over https:// where you can. Over plain http:// the password crosses your network unencrypted.

**Desk boxes.** To put boB on a Freenove display with a web browser, follow [box/INSTALL.md](box/INSTALL.md). What it does is in [box/README.md](box/README.md).

![Six desk box screens: content, talking, listening, a stick figure show, the battery level, and asking to update](docs/desk-box-screens.png)

The two kinds side by side, 3.5" and 2.8":

![The 3.5 inch and 2.8 inch screens at their relative sizes](docs/desk-box-sizes.png)

When nobody needs him, boB watches stick figures put on a show. This one got a go-kart:

<img src="docs/go-kart.gif" width="512" alt="A stick figure hops into a red go-kart and races across the screen a few times while boB watches">

(These are what the box's own drawing code makes, in a drawn frame, not photos.)

## Make your own boB

What goes into the 2.8" one:

| Part | |
|---|---|
| **Display** | [Freenove ESP32-S3 display, 2.8" 240x320 IPS touch screen](https://www.amazon.com/dp/B0FSQF6FKN), the black FNK0104B. It has a built-in microphone and comes with a small speaker |
| **Case** | [Freenove FNK0104B 2.8" ESP32 display enclosure](https://makerworld.com/en/models/3869966-freenove-fnk0104b-2-8-esp32-display-enclosure#profileId-4480355) on MakerWorld, to 3D print. It has an opening for the microphone, holders for the speaker, and a back that clips on |
| **Screws** | Four M3 x 4, to hold the board. The case's designer used self-tapping ones |
| **Weight** (optional) | [Wheel weights](https://www.amazon.com/dp/B0CLDF7FDR), inside the case. boB works fine without them: they just make him feel more solid, and help him stay put when you tap him. These are lead-free: six strips of eight 1/4 oz pieces, 12 oz in all. Use as many as fit |
| **Cable** | USB, one that carries data and not only power, to load boB the first time |

1. Plug in the speaker, load boB with a web browser and connect him to your server: [box/INSTALL.md](box/INSTALL.md). Do this first, while everything is easy to reach.
2. Check the picture, touch, microphone and speaker.
3. Print the case. Screw the board in, and put the speaker in its holders.
4. If you're using weights, put them in the bottom. They're metal: keep them from touching the board, and away from its Wi-Fi antenna.
5. Clip the back on.

The case only fits the 2.8" display. boB runs on the 3.5" one (FNK0104N) too, but that needs a different case. The 2.8" program is new and hasn't been tried on a real board yet.

## More about how it works

**Movies and shows** come through [Seerr](https://seerr.dev). Make a local user for boB there, then an admin gives Seerr's address, as seen from inside the
container, and that user's email and password in Settings > Connections. Then everyone can say things like "find me the movie Dune" or "get season 2 of Fargo".
Nothing is requested before a yes or a clear pick. All requests come from that one user, so its permissions in Seerr decide whether they need approval first, and
its limits count for everyone together. boB's log says who asked. If your library has a name of its own, give it there too, and boB uses it instead of "Jellyfin".

boB checks every five minutes whether something arrived, and tells whoever asked. Desk boxes say it aloud too, but not between 10 at night and 8 in the morning.

**"Hey Bob, good morning"** gets you a short briefing: the weather, today's reminders, and what's new in the library since the last time, or at least the last day.
It's put together by code in `buddy/briefing.py`, not by the AI, so nothing in it is made up.

**Email.** Also under Connections: a mail server (SMTP), its username and password, and the address to send from. boB uses it for codes and
forgotten passwords. What it looks like is in `buddy/letters.py`. The connection is always encrypted. Like the other keys, both passwords are stored unencrypted in the memory file, and are never shown again.

**Devices.** Settings > Your devices makes a key for one device. It's shown once; only a hash of it is stored. A device acts as
you in chat, but can't open settings, and can't use Home Assistant unless you tick it. Send the key with every request:

    curl -H "Authorization: Bearer $BOB_KEY" -H "Content-Type: application/json" -d '{"text":"hello"}' http://SERVER:8090/api/v1/ask

| Under `/api/v1/` | |
|---|---|
| `GET me` | whose key this is, what it may do, boB's version, and whether voice, ears and wake word are on |
| `POST ask` `{"text", "unsure"}` | waits for the answer: `{"id", "ok", "reply", "face", "thought", "scene", "asks"}`. `asks`: he's waiting for an answer |
| `POST send` `{"text", "unsure"}` | the same without waiting; the answer arrives in `events` |
| `GET events` | live updates (Server-Sent Events): `hello`, `msg`, `busy`, `face`, `scene`, `ringing` (what the alarm is about, or "" once stopped) |
| `POST quiet` `{}` | stop a ringing alarm, or never mind what boB just asked |
| `POST listen` | 16 kHz 16-bit mono samples, as `application/octet-stream`; returns `{"text", "unsure"}` |
| `GET voice/ID/N` | sentence N (from 0) of message ID as a WAV; the `X-Parts` header says how many there are |
| `GET wake` | WebSocket: send samples as binary, get `hey` and `stop` |
| `GET box` | WebSocket: everything the desk box needs, see `box/README.md` |

**The Android app** (`android/`) is boB's web page with its own icon, so it rarely needs an update when the server gets one. Install `boB-VERSION-android.apk` from a
release and type the address you open boB with in a browser: the microphone needs an `https://` one. To change the address later, hold the app's icon. "Hey Bob"
only listens while the app is on screen. Reminders and news come as notifications when it isn't, if you allow them. The phone fetches what's coming whenever you
leave the app, and otherwise about every 15 minutes (Android may take longer for apps you hardly open), then rings by itself, even without a connection. So a
short timer you set on a desk box may ring there but not on the phone. `android/build.sh` builds it, and says what it needs. Keep a copy of its signing key: without it, phones refuse updates.

**Tests:**

    docker run --rm -v "$PWD":/src:ro -w /src python:3.13-slim sh -c "pip install -q pytest pytest-asyncio numpy && python -m pytest -q -p no:cacheprovider"

The idle stick figure scenes are in `buddy/show.js`. After changing them, run `node box/tools/make_show.js`.

**Versions.** The server and the desk box share one version, like 0.6, and must match. For a new one, change it in `buddy/__init__.py` and
`box/src/version.h` (a test checks they agree), say what changed in [CHANGELOG.md](CHANGELOG.md), and run
`box/tools/release.sh` to build the box's program. It makes a folder for the version
in `releases/`, to commit: once the server is updated from it, send it to a box in Settings > Devices, and that box asks on its screen to update too. The newest five versions stay there. Each
[release](https://github.com/theAltaran/bob-server/releases) is tagged `v0.6`, with that version's code and the files to load on each kind of box, named
`boB-VERSION-BOARD-update-0xe000.bin` (keeps the box's settings) and `boB-VERSION-BOARD-full-0x0.bin` (a new box).

**The desk box** (an ESP32-S3 with a screen, microphone and speaker): see `box/README.md`.
