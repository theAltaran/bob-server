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
        from faster_whisper.vad import get_vad_model

        self._model = WhisperModel(folder, device="cpu", compute_type="int8", cpu_threads=_THREADS, local_files_only=True)
        self._lock = threading.Lock()
        self._voices, self._voices_lock = get_vad_model(), threading.Lock()

    def speaking(self, samples: bytes) -> bool:
        """Whether someone is talking at the end of `samples` (about a second), however quiet the microphone is."""
        import numpy as np

        sound = np.frombuffer(samples, "<i2").astype("float32") / 32768
        sound = sound[len(sound) % 512:]
        if not len(sound):
            return False
        sound = sound - sound.mean()
        sound *= min(200, 0.3 / max(1e-6, float(np.abs(sound).max())))
        with self._voices_lock:
            return float(np.max(np.ravel(self._voices(sound))[-3:])) > 0.5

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
