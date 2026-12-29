"""The voice: Piper, running on the processor inside this container. No internet or graphics card needed."""

import io
import logging
import re
import threading
import wave
from collections import OrderedDict
from pathlib import Path

log = logging.getLogger("buddy.voice")

_THREADS = 4  # plenty for faster-than-real-time speech, and leaves the server's other cores alone
_CACHE = 40
_SYMBOLS = re.compile("[\U0001F000-\U0001FAFF\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D*_`#•“”]")


def parts(text: str) -> list[str]:
    """`text` as it should be spoken, cut into sentences so the first can play while the next is made."""
    text = _SYMBOLS.sub("", text)
    text = re.sub(r"\bboB\b", "Bob", text)  # or it gets spelled out
    out: list[str] = []
    for piece in re.split(r"\n+|(?<=[.!?])\s+", text):
        piece = piece.strip()
        if not re.search(r"\w", piece):
            continue
        if out and len(out[-1]) < 20:
            out[-1] += ("" if out[-1][-1] in ".!?,:;" else ".") + " " + piece
        else:
            out.append(piece)
    return out


class Voice:
    def __init__(self, folder: "str | Path", name: str) -> None:
        import onnxruntime
        from piper_tts import PiperVoice

        path = Path(folder) / f"{name}.onnx"
        self._piper = PiperVoice.load(path)
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = _THREADS  # Piper itself offers no setting for this
        self._piper.session = onnxruntime.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
        self._lock = threading.Lock()
        self._made: OrderedDict[str, bytes] = OrderedDict()

    def say(self, sentence: str) -> bytes:
        """`sentence` as a WAV file."""
        with self._lock:
            if sentence in self._made:
                self._made.move_to_end(sentence)
                return self._made[sentence]
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wav:
                self._piper.synthesize_wav(sentence, wav)
            self._made[sentence] = buf.getvalue()
            if len(self._made) > _CACHE:
                self._made.popitem(last=False)
            return buf.getvalue()


def load(folder: str, name: str) -> Voice | None:
    """The voice, or None if it is switched off or broken: boB still works silently."""
    if name.lower() in ("", "off", "none"):
        return None
    try:
        return Voice(folder, name)
    except Exception as exc:
        log.error("no voice (%s: %s); carrying on without one", type(exc).__name__, exc)
        return None
