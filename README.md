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

There is no login, so keep it on the home network: don't port-forward it.

**Tests:**

    docker run --rm -v "$PWD":/src:ro -w /src python:3.13-slim sh -c "pip install -q pytest pytest-asyncio && python -m pytest -q -p no:cacheprovider"

The idle stick figure scenes are in `buddy/show.js`.
