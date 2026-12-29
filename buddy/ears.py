"""The ears: Whisper, running on the processor inside this container. Recordings are never saved or sent anywhere."""

import logging
import threading

log = logging.getLogger("buddy.ears")

RATE = 16000  # recordings arrive as 16-bit mono samples at this rate
MAX_SECONDS = 60
_THREADS = 4
_CLEAR = -0.36  # average log-probability. In noisy tests, mistakes scored -0.39 and below


class Ears:
    def __init__(self, folder: str) -> None:
        from faster_whisper import WhisperModel

        self._model = WhisperModel(folder, device="cpu", compute_type="int8", cpu_threads=_THREADS, local_files_only=True)
        self._lock = threading.Lock()

    def hear(self, samples: bytes) -> tuple[str, bool]:
        """The words in a recording ("" if nobody spoke), and whether they were clear."""
        import numpy as np

        sound = np.frombuffer(samples, "<i2").astype("float32") / 32768
        with self._lock:
            pieces, _ = self._model.transcribe(sound, language="en", beam_size=5, vad_filter=True, without_timestamps=True,
                                               condition_on_previous_text=False)
            pieces = list(pieces)
            return " ".join(p.text.strip() for p in pieces).strip(), all(p.avg_logprob > _CLEAR for p in pieces)


def load(folder: str) -> Ears | None:
    """The ears, or None if switched off or broken: typing still works."""
    if folder.lower() in ("", "off", "none"):
        return None
    try:
        return Ears(folder)
    except Exception as exc:
        log.error("can't listen (%s: %s); typing still works", type(exc).__name__, exc)
        return None
