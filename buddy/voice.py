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


#: The ones built in (see Dockerfile), in the order the settings show them.
LABELS = {
    "en_US-ryan-medium": "Ryan, American man", "en_US-joe-medium": "Joe, American man", "en_US-john-medium": "John, American man",
    "en_US-norman-medium": "Norman, American man", "en_US-kristin-medium": "Kristin, American woman", "en_GB-cori-medium": "Cori, English woman",
    "en_GB-alba-medium": "Alba, Scottish woman", "en_GB-northern_english_male-medium": "Northern English man",
}
SPEEDS = {"0.85": "Slow", "1": "Normal", "1.15": "Quick", "1.3": "Fast"}
_LOADED = 3  # voices kept ready at once, at about 100 MB each. Another takes a moment to load


class Voice:
    def __init__(self, path: Path) -> None:
        import onnxruntime
        from piper_tts import PiperVoice

        self._piper = PiperVoice.load(path)
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = _THREADS  # Piper itself offers no setting for this
        self._piper.session = onnxruntime.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])

    def say(self, sentence: str, speed: float) -> bytes:
        from piper_tts import SynthesisConfig

        buf = io.BytesIO()
        with wave.open(buf, "wb") as wav:
            self._piper.synthesize_wav(sentence, wav, SynthesisConfig(length_scale=self._piper.config.length_scale / speed))
        return buf.getvalue()


class Voices:
    """Every voice in the folder. Each person picks one; `default` is for those who haven't."""

    def __init__(self, folder: "str | Path", default: str) -> None:
        found = {p.stem: p for p in sorted(Path(folder).glob("*.onnx"))}
        self._paths = {n: found[n] for n in [*(n for n in LABELS if n in found), *(n for n in found if n not in LABELS)]}
        if not self._paths:
            raise FileNotFoundError("no voices")
        if default not in self._paths:
            log.warning("there's no voice called %r. There are: %s", default, ", ".join(self._paths))
            default = next(iter(self._paths))
        self.default = default
        self._loaded: OrderedDict[str, Voice] = OrderedDict()
        self._lock = threading.Lock()
        self._made: OrderedDict[tuple, bytes] = OrderedDict()
        self._voice(default)  # so the first answer isn't late, and a broken one shows up now

    def labels(self) -> dict[str, str]:
        return {n: LABELS.get(n, n) for n in self._paths}

    def _voice(self, name: str) -> Voice:
        if name not in self._loaded:
            while len(self._loaded) >= _LOADED:
                self._loaded.popitem(last=False)
            self._loaded[name] = Voice(self._paths[name])
        self._loaded.move_to_end(name)
        return self._loaded[name]

    def say(self, sentence: str, name: str = "", speed: str = "1") -> bytes:
        """`sentence` as a WAV file."""
        name, speed = name if name in self._paths else self.default, speed if speed in SPEEDS else "1"
        key = sentence, name, speed
        with self._lock:
            if key not in self._made:
                self._made[key] = self._voice(name).say(sentence, float(speed))
                if len(self._made) > _CACHE:
                    self._made.popitem(last=False)
            self._made.move_to_end(key)
            return self._made[key]


def load(folder: str, default: str) -> Voices | None:
    """The voices, or None if they're broken: boB still works silently."""
    try:
        return Voices(folder, default)
    except Exception as exc:
        log.error("no voice (%s: %s); carrying on without one", type(exc).__name__, exc)
        return None
