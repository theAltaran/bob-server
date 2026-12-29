# bob-server

boB as a web page on a home server: chat, memory, reminders and lists. Python, using a local Ollama model, with a built-in
voice (Piper, on the processor). `BUDDY_VOICE` in `.env` picks the voice, or `off`.
It listens with Whisper, also on the processor. The microphone needs an https:// address.
`wake/` holds the "Hey Bob" and "stop" models; `BUDDY_WAKE=off` switches them off.

The code and settings (`.env`) are in this folder. The memory, `buddy.db`, is in `DATA_DIR`:
`/data/dockerData/bob-server`.

    docker compose up -d --build     # start, or apply code changes
    docker compose logs -f           # watch the log
    docker compose down              # stop

**Moving it:** run `docker compose down`, copy this folder (including the hidden `.env`) and the `DATA_DIR`
folder to a machine with Docker, set `DATA_DIR` to its new place, and start it. The data must be owned by user 1000. If Ollama moves too, update `OLLAMA_URL`.

For Home Assistant, put a non-admin user's long-lived token in `HA_TOKEN` in `.env`, and expose devices under
Settings > Voice assistants > Expose.

Behind a reverse proxy, list your domains in `BUDDY_DOMAINS` in `.env`.

**Accounts.** The first time, open the page and enter the setup code from boB's log to make the admin account
(`docker compose logs bob | grep "setup code"`). It keeps everything boB remembered before there were accounts; a copy of the
old memory is saved beside it as `buddy-before-accounts.db`. Add people under Settings > People and tick what each may use.
Everyone has their own chat, memory, reminders and lists. New kinds of permission go in `PERMISSIONS` in `buddy/accounts.py`.

Forgot a password: `docker compose exec bob python -m buddy reset-password NAME`.

Sign in over https:// where you can. Over plain http:// the password crosses your network unencrypted.

**Devices.** Settings > Your devices makes a key for one device. It's shown once; only a hash of it is stored. A device acts as
you in chat, but can't open settings, and can't use Home Assistant unless you tick it. Send the key with every request:

    curl -H "Authorization: Bearer $BOB_KEY" -H "Content-Type: application/json" -d '{"text":"hello"}' http://SERVER:8090/api/v1/ask

| Under `/api/v1/` | |
|---|---|
| `GET me` | whose key this is, what it may do, and whether voice, ears and wake word are on |
| `POST ask` `{"text", "unsure"}` | waits for the answer: `{"id", "ok", "reply", "face", "thought", "scene"}` |
| `POST send` `{"text", "unsure"}` | the same without waiting; the answer arrives in `events` |
| `GET events` | live updates (Server-Sent Events): `hello`, `msg`, `busy`, `face`, `scene` |
| `POST listen` | 16 kHz 16-bit mono samples, as `application/octet-stream`; returns `{"text", "unsure"}` |
| `GET voice/ID/N` | sentence N (from 0) of message ID as a WAV; the `X-Parts` header says how many there are |
| `GET wake` | WebSocket: send samples as binary, get `hey` and `stop` |

**Tests:**

    docker run --rm -v "$PWD":/src:ro -w /src python:3.13-slim sh -c "pip install -q pytest pytest-asyncio && python -m pytest -q -p no:cacheprovider"

The idle stick figure scenes are in `buddy/show.js`.
